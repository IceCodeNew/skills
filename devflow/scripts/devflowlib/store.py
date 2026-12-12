from __future__ import annotations

import hashlib
import io
import os
import shutil
import tarfile
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .gitrepo import BRANCH, DevflowError, Repo, run, succeeds

SNAPSHOT_FILE = "workflow.tar.age"
# A fixed author keeps the user's name and email out of a branch that may leak.
COMMIT_ENV = {
    "GIT_AUTHOR_NAME": "devflow",
    "GIT_AUTHOR_EMAIL": "devflow@localhost",
    "GIT_COMMITTER_NAME": "devflow",
    "GIT_COMMITTER_EMAIL": "devflow@localhost",
}


@dataclass(frozen=True)
class Keys:
    identity: Path
    recipient: str


def require_age() -> None:
    missing = [tool for tool in ("age", "age-keygen") if shutil.which(tool) is None]
    if missing:
        raise DevflowError(
            f"找不到 {'、'.join(missing)}。先安装 age（https://github.com/FiloSottile/age），"
            "例如 `brew install age` 或 `sudo apt install age`。"
        )


def create_keys(repo: Repo, identity: Path) -> tuple[Keys, bool]:
    identity = identity.expanduser().resolve()
    parent = next((path for path in identity.parents if path.is_dir()), identity)
    if succeeds(["git", "rev-parse", "--show-toplevel"], parent) or identity.is_relative_to(repo.common_dir):
        raise DevflowError(f"身份文件 {identity} 位于 Git 工作树或仓库目录内。请在仓库外选择密钥文件。")
    created = not identity.exists()
    if created:
        identity.parent.mkdir(parents=True, exist_ok=True)
        run(["age-keygen", "-o", str(identity)], repo.top)
    recipient = run(["age-keygen", "-y", str(identity)], repo.top).decode().strip()
    repo.set_config("devflow.identity", str(identity))
    repo.set_config("devflow.recipient", recipient)
    return Keys(identity=identity, recipient=recipient), created


def read_keys(repo: Repo) -> Keys:
    identity = repo.config("devflow.identity")
    recipient = repo.config("devflow.recipient")
    if identity is None or recipient is None:
        raise DevflowError("本仓库还没有初始化 devflow，先运行 init。")
    return Keys(identity=Path(identity), recipient=recipient)


def identity_problem(keys: Keys) -> str | None:
    if keys.identity.is_file():
        return None
    return (
        f"身份文件 {keys.identity} 不存在，无法解密流程分支上的版本，也无法保存新版本。"
        "找回该文件后重试；找不回时，按 SKILL.md 常见问题中的“需要重新初始化”处理。"
    )


def require_identity(keys: Keys) -> None:
    problem = identity_problem(keys)
    if problem is not None:
        raise DevflowError(problem)


def pack(directory: Path) -> bytes:
    buffer = io.BytesIO()
    files = sorted(
        path
        for path in directory.rglob("*")
        if path.is_file()
        and not path.is_symlink()
        and not any(part.startswith(".") for part in path.relative_to(directory).parts)
    )
    # Fixed metadata makes equal content pack to equal bytes, so save can skip no-op snapshots.
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.PAX_FORMAT) as archive:
        for path in files:
            data = path.read_bytes()
            info = tarfile.TarInfo(path.relative_to(directory).as_posix())
            info.size = len(data)
            info.mode = 0o644
            info.mtime = 0
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def fingerprint(directory: Path) -> str:
    return hashlib.sha256(pack(directory)).hexdigest()


def unpack(data: bytes, destination: Path) -> None:
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        for member in archive.getmembers():
            parts = PurePosixPath(member.name).parts
            if not member.isfile() or member.name.startswith("/") or ".." in parts:
                raise DevflowError(f"快照中有不允许的条目：{member.name}")
            target = destination.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.extractfile(member).read())


def encrypt(repo: Repo, data: bytes, keys: Keys) -> bytes:
    recipient = run(["age-keygen", "-y", str(keys.identity)], repo.top).decode().strip()
    if recipient != keys.recipient:
        raise DevflowError("devflow.recipient 与身份文件的公钥不符。请核对仓库的加密配置。")
    return run(["age", "--encrypt", "--recipient", keys.recipient], repo.top, input=data)


def decrypt(repo: Repo, data: bytes, keys: Keys) -> bytes:
    require_identity(keys)
    return run(["age", "--decrypt", "--identity", str(keys.identity)], repo.top, input=data)


def tip(repo: Repo) -> str | None:
    if not succeeds(["git", "rev-parse", "--verify", "--quiet", f"{BRANCH}^{{commit}}"], repo.top):
        return None
    return repo.git("rev-parse", f"{BRANCH}^{{commit}}")


def resolve(repo: Repo, rev: str) -> str:
    branch_tip = tip(repo)
    if branch_tip is None:
        raise DevflowError("流程分支不存在，先运行 init。")
    if not succeeds(["git", "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"], repo.top):
        raise DevflowError(f"找不到版本 {rev}。")
    commit = repo.git("rev-parse", f"{rev}^{{commit}}")
    if not succeeds(["git", "merge-base", "--is-ancestor", commit, branch_tip], repo.top):
        raise DevflowError(f"{rev} 不是流程分支上的版本。")
    return commit


def read_snapshot(repo: Repo, commit: str, keys: Keys) -> bytes:
    return decrypt(repo, repo.git_bytes("cat-file", "blob", f"{commit}:{SNAPSHOT_FILE}"), keys)


def write_snapshot(repo: Repo, packed: bytes, keys: Keys, parent: str | None) -> str:
    blob = repo.git("hash-object", "-w", "--stdin", input=encrypt(repo, packed, keys))
    tree = repo.git("mktree", input=f"100644 blob {blob}\t{SNAPSHOT_FILE}\n".encode())
    parents = ["-p", parent] if parent else []
    # UTC keeps the user's time zone out of the branch, like the fixed author keeps their name out.
    now = f"@{int(time.time())} +0000"
    env = {**os.environ, **COMMIT_ENV, "GIT_AUTHOR_DATE": now, "GIT_COMMITTER_DATE": now}
    commit = repo.git(
        "commit-tree", "--no-gpg-sign", tree, *parents, "-m", "devflow snapshot", env=env
    )
    repo.git("update-ref", BRANCH, commit, parent or "")
    return commit


@dataclass(frozen=True)
class History:
    count: int
    last_saved: str


def history(repo: Repo) -> History | None:
    if tip(repo) is None:
        return None
    count = int(repo.git("rev-list", "--count", BRANCH))
    last_saved = repo.git("log", "-1", "--format=%cd", "--date=format-local:%Y-%m-%d %H:%M", BRANCH)
    return History(count=count, last_saved=last_saved)
