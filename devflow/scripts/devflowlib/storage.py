from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import subprocess
import tarfile
import time
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

BRANCH_NAME = "_local/devflow"
BRANCH = f"refs/heads/{BRANCH_NAME}"
DATA_DIR, ENTRY_FILE, SNAPSHOT_FILE, MIN_GIT = "devflow", "AGENTS.md", "workflow.tar.age", (2, 31)
SKILL_DIR = Path(__file__).resolve().parents[2]
ASSETS, CLI, FORMAT_REFERENCE = SKILL_DIR / "assets", SKILL_DIR / "scripts/devflow.py", SKILL_DIR / "references/format.md"
# Git hooks export repository paths that take precedence over the subprocess working directory.
REPO_OVERRIDES = {
    "GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_GRAFT_FILE", "GIT_SHALLOW_FILE", "GIT_PREFIX",
    "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS", "GIT_IMPLICIT_WORK_TREE", "GIT_REPLACE_REF_BASE", "GIT_NAMESPACE", "GIT_CONFIG",
}
# A fixed author keeps the user's name and email out of a branch that may leak.
COMMIT_ENV = {"GIT_AUTHOR_NAME": "devflow", "GIT_AUTHOR_EMAIL": "devflow@localhost", "GIT_COMMITTER_NAME": "devflow", "GIT_COMMITTER_EMAIL": "devflow@localhost"}


class DevflowError(Exception):
    pass


def _exec(cmd: list[str], cwd: Path, input: bytes | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[bytes]:
    if cmd[0] == "git":
        env = {k: v for k, v in (os.environ if env is None else env).items() if k not in REPO_OVERRIDES}
    try:
        return subprocess.run(cmd, cwd=cwd, input=input, env=env, capture_output=True)
    except FileNotFoundError as error:
        raise DevflowError(f"无法启动 {cmd[0]}，请检查安装位置和 PATH：{error}") from error


def run(cmd: list[str], cwd: Path, input: bytes | None = None, env: dict[str, str] | None = None) -> bytes:
    res = _exec(cmd, cwd, input=input, env=env)
    if res.returncode != 0:
        raise DevflowError(f"命令 {' '.join(cmd[:3])} 失败：{res.stderr.decode(errors='replace').strip()}")
    return res.stdout


@dataclass(frozen=True)
class Repo:
    top: Path
    common_dir: Path
    data_dir: Path
    workflow_dir: Path
    entry_file: Path

    @contextmanager
    def edit(self) -> Iterator[None]:
        self.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.data_dir / "edit.lock").open("a+b") as lock:
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except (BlockingIOError, PermissionError) as error:
                raise DevflowError("流程正在由其他会话修改。请在保存结束后刷新页面并重试。") from error
            yield

    def git(self, *args: str, input: bytes | None = None, env: dict[str, str] | None = None) -> str:
        return os.fsdecode(run(["git", *args], self.top, input=input, env=env).removesuffix(b"\n"))

    def git_opt(self, *args: str) -> bytes | None:
        res = _exec(["git", *args], self.top)
        return res.stdout if res.returncode == 0 else None

    def config(self, key: str, *, all_values: bool = False) -> list[str] | str | None:
        if all_values:
            out = self.git_opt("config", "--local", "--null", "--get-all", key)
            return [os.fsdecode(v) for v in out.split(b"\0") if v] if out else []
        out = self.git_opt("config", "--local", "--get", key)
        return os.fsdecode(out.removesuffix(b"\n")) if out is not None else None


def find_repo(cwd: Path) -> Repo:
    version = run(["git", "version"], cwd).decode()
    if not (m := re.search(r"(\d+)\.(\d+)", version)) or (int(m[1]), int(m[2])) < MIN_GIT:
        raise DevflowError(f"需要 git {MIN_GIT[0]}.{MIN_GIT[1]} 及以上版本，当前是 {version.strip()}。")
    try:
        top = Path(os.fsdecode(run(["git", "rev-parse", "--show-toplevel"], cwd).removesuffix(b"\n")))
        common = Path(os.fsdecode(run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd).removesuffix(b"\n")))
    except DevflowError as error:
        raise DevflowError(f"当前目录不在 git 工作树中：{cwd}") from error
    data = common / DATA_DIR
    return Repo(top, common, data, data / "workflow", data / ENTRY_FILE)


def require_age() -> None:
    if missing := [t for t in ("age", "age-keygen") if shutil.which(t) is None]:
        raise DevflowError(f"找不到 {'、'.join(missing)}。先安装 age（https://github.com/FiloSottile/age），例如 `brew install age` 或 `sudo apt install age`。")


def create_keys(repo: Repo, identity: Path) -> tuple[tuple[Path, str], bool]:
    identity = identity.expanduser().resolve()
    parent = next((p for p in identity.parents if p.is_dir()), identity)
    # safe.bareRepository=explicit prevents Git from discovering a bare repository by cwd.
    inside_git = any((d / ".git").exists() or ((d / "HEAD").exists() and (d / "objects").is_dir()) for d in identity.parents)
    if inside_git or identity.is_relative_to(repo.common_dir) or _exec(["git", "rev-parse", "--git-dir"], parent).returncode == 0:
        raise DevflowError(f"身份文件 {identity} 位于 Git 工作树或仓库目录内。请在仓库外选择密钥文件。")
    created = not identity.exists()
    if created:
        identity.parent.mkdir(parents=True, exist_ok=True)
        run(["age-keygen", "-o", str(identity)], repo.top)
    recipient = run(["age-keygen", "-y", str(identity)], repo.top).decode().strip()
    repo.git("config", "--local", "devflow.identity", str(identity))
    repo.git("config", "--local", "devflow.recipient", recipient)
    return (identity, recipient), created


def read_keys(repo: Repo) -> tuple[Path, str]:
    identity, recipient = repo.config("devflow.identity"), repo.config("devflow.recipient")
    if identity is None or recipient is None:
        raise DevflowError("本仓库还没有初始化 devflow，先运行 init。")
    return Path(identity), recipient


def identity_problem(identity: Path) -> str | None:
    return None if identity.is_file() else f"身份文件 {identity} 不存在，无法解密流程分支上的版本，也无法保存新版本。找回该文件后重试；找不回时，按 references/format.md 的“重建流程”步骤备份并重建。"


def pack(directory: Path) -> bytes:
    buf = io.BytesIO()
    files = sorted(p for p in directory.rglob("*") if p.is_file() and not p.is_symlink() and not any(part.startswith(".") for part in p.relative_to(directory).parts))
    # Fixed metadata makes equal content pack to equal bytes, so save can skip no-op snapshots.
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as archive:
        for p in files:
            data = p.read_bytes()
            info = tarfile.TarInfo(p.relative_to(directory).as_posix())
            info.size, info.mode, info.mtime = len(data), 0o644, 0
            archive.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def fingerprint(packed: bytes) -> str:
    return hashlib.sha256(packed).hexdigest()


def unpack(data: bytes, destination: Path) -> None:
    root = destination.resolve()
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        for m in archive.getmembers():
            parts = PurePosixPath(m.name).parts
            bad = not m.isfile() or not parts or m.name.startswith("/") or ".." in parts or "\\" in m.name or ":" in m.name
            target = root.joinpath(*parts).resolve() if not bad else root
            if bad or not target.is_relative_to(root) or target == root:
                raise DevflowError(f"快照中有不允许的条目：{m.name}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.extractfile(m).read())


def tip(repo: Repo, ref: str = BRANCH) -> str | None:
    out = repo.git_opt("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    return os.fsdecode(out.removesuffix(b"\n")) if out is not None else None


def resolve(repo: Repo, rev: str) -> str:
    if (branch_tip := tip(repo)) is None:
        raise DevflowError("流程分支不存在，先运行 init。")
    if (commit := tip(repo, rev)) is None:
        raise DevflowError(f"找不到版本 {rev}。")
    if repo.git_opt("merge-base", "--is-ancestor", commit, branch_tip) is None:
        raise DevflowError(f"{rev} 不是流程分支上的版本。")
    return commit


def read_snapshot(repo: Repo, commit: str, keys: tuple[Path, str]) -> bytes:
    if problem := identity_problem(keys[0]):
        raise DevflowError(problem)
    blob = run(["git", "cat-file", "blob", f"{commit}:{SNAPSHOT_FILE}"], repo.top)
    return run(["age", "--decrypt", "--identity", str(keys[0])], repo.top, input=blob)


def write_snapshot(repo: Repo, packed: bytes, keys: tuple[Path, str], parent: str | None, rollback: ExitStack) -> str:
    identity, recipient = keys
    if run(["age-keygen", "-y", str(identity)], repo.top).decode().strip() != recipient:
        raise DevflowError("devflow.recipient 与身份文件的公钥不符。请核对仓库的加密配置。")
    blob = repo.git("hash-object", "-w", "--stdin", input=run(["age", "--encrypt", "--recipient", recipient], repo.top, input=packed))
    tree = repo.git("mktree", input=f"100644 blob {blob}\t{SNAPSHOT_FILE}\n".encode())
    # UTC keeps the user's time zone out of the branch, like the fixed author keeps their name out.
    now = f"@{int(time.time())} +0000"
    env = {**os.environ, **COMMIT_ENV, "GIT_AUTHOR_DATE": now, "GIT_COMMITTER_DATE": now}
    commit = repo.git("commit-tree", "--no-gpg-sign", tree, *(["-p", parent] if parent else []), "-m", "devflow snapshot", env=env)
    # Git can be interrupted in a committed hook after moving the ref but before returning.
    rollback.callback(lambda: tip(repo) == commit and repo.git("update-ref", *(["-d", BRANCH, commit] if parent is None else [BRANCH, parent, commit])))
    repo.git("update-ref", BRANCH, commit, parent or "")
    return commit


def history(repo: Repo) -> tuple[int, str] | None:
    if tip(repo) is None:
        return None
    return int(repo.git("rev-list", "--count", BRANCH)), repo.git("log", "-1", "--format=%cd", "--date=format-local:%Y-%m-%d %H:%M", BRANCH)
