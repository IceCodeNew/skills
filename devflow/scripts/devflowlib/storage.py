from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

BRANCH_NAME = "_local/devflow"
BRANCH = f"refs/heads/{BRANCH_NAME}"
DATA_DIR = "devflow"
ENTRY_FILE = "AGENTS.md"
SNAPSHOT_FILE = "workflow.tar.age"
MIN_GIT = (2, 31)
MAX_SNAPSHOT_MEMBERS = 500
MAX_SNAPSHOT_BYTES = 16 * 1024 * 1024
SKILL_DIR = Path(__file__).resolve().parents[2]
ASSETS = SKILL_DIR / "assets"
CLI = SKILL_DIR / "scripts/devflow.py"
FORMAT_REFERENCE = SKILL_DIR / "references/format.md"
# Git hooks export repository paths that take precedence over the subprocess working directory.
REPO_OVERRIDES = {
    "GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_GRAFT_FILE", "GIT_SHALLOW_FILE", "GIT_PREFIX",
    "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS", "GIT_IMPLICIT_WORK_TREE", "GIT_REPLACE_REF_BASE", "GIT_NAMESPACE", "GIT_CONFIG",
}
# A fixed author keeps the user's name and email out of a branch that may leak.
COMMIT_ENV = {
    "GIT_AUTHOR_NAME": "devflow",
    "GIT_AUTHOR_EMAIL": "devflow@localhost",
    "GIT_COMMITTER_NAME": "devflow",
    "GIT_COMMITTER_EMAIL": "devflow@localhost",
}


class DevflowError(Exception):
    pass


def _exec(cmd: list[str], cwd: Path, input: bytes | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[bytes]:
    if cmd[0] == "git":
        env = {k: v for k, v in (os.environ if env is None else env).items() if k not in REPO_OVERRIDES}
    try:
        return subprocess.run(cmd, cwd=cwd, input=input, env=env, capture_output=True, check=False)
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
            return [os.fsdecode(value) for value in out.split(b"\0") if value] if out else []
        out = self.git_opt("config", "--local", "--get", key)
        return os.fsdecode(out.removesuffix(b"\n")) if out is not None else None


def find_repo(cwd: Path) -> Repo:
    version = run(["git", "version"], cwd).decode()
    if not (match := re.search(r"(\d+)\.(\d+)", version)) or (int(match[1]), int(match[2])) < MIN_GIT:
        raise DevflowError(f"需要 git {MIN_GIT[0]}.{MIN_GIT[1]} 及以上版本，当前是 {version.strip()}。")
    try:
        top = Path(os.fsdecode(run(["git", "rev-parse", "--show-toplevel"], cwd).removesuffix(b"\n")))
        common = Path(os.fsdecode(run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd).removesuffix(b"\n")))
    except DevflowError as error:
        raise DevflowError(f"当前目录不在 git 工作树中：{cwd}") from error
    data = common / DATA_DIR
    return Repo(top, common, data, data / "workflow", data / ENTRY_FILE)


def require_age() -> None:
    if missing := [tool for tool in ("age", "age-keygen") if shutil.which(tool) is None]:
        raise DevflowError(f"找不到 {'、'.join(missing)}。先安装 age（https://github.com/FiloSottile/age），例如 `brew install age` 或 `sudo apt install age`。")


def ensure_outside_git(
    repo: Repo,
    path: Path,
    label: str,
    *,
    reject_symlink: bool = False,
    hint: str = "请在仓库外选择路径。",
) -> Path:
    expanded = path.expanduser()
    if reject_symlink and expanded.is_symlink():
        raise DevflowError(f"{label} {expanded} 是符号链接，不能直接写入。")
    resolved = expanded.resolve()
    parent = next((item for item in (resolved, *resolved.parents) if item.is_dir()), resolved)
    # safe.bareRepository=explicit prevents Git from discovering a bare repository by cwd.
    inside_git = any(
        (directory / ".git").exists() or ((directory / "HEAD").exists() and (directory / "objects").is_dir())
        for directory in (resolved, *resolved.parents)
    )
    if inside_git or resolved.is_relative_to(repo.common_dir.resolve()) or _exec(["git", "rev-parse", "--git-dir"], parent).returncode == 0:
        raise DevflowError(f"{label} {resolved} 位于 Git 工作树或仓库目录内。{hint}")
    return resolved


def write_private_file(repo: Repo, output: Path, data: bytes) -> Path:
    target = ensure_outside_git(repo, output, "输出文件", reject_symlink=True)
    if target.is_dir():
        raise DevflowError(f"输出路径 {target} 是目录，不是文件。")
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=".devflow-out-")
    tmp_path = Path(tmp_name)
    try:
        try:
            if hasattr(os, "fchmod"):
                os.fchmod(fd, 0o600)
            else:
                os.chmod(tmp_path, 0o600)
            stream = os.fdopen(fd, "wb")
        except BaseException:
            os.close(fd)
            raise
        with stream:
            stream.write(data)
        os.replace(tmp_path, target)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    return target


def create_keys(repo: Repo, identity: Path) -> tuple[tuple[Path, str], bool]:
    identity = ensure_outside_git(repo, identity, "身份文件", hint="请在仓库外选择密钥文件。")
    created = not identity.exists()
    if created:
        identity.parent.mkdir(parents=True, exist_ok=True)
        run(["age-keygen", "-o", str(identity)], repo.top)
    recipient = run(["age-keygen", "-y", str(identity)], repo.top).decode().strip()
    repo.git("config", "--local", "devflow.identity", str(identity))
    repo.git("config", "--local", "devflow.recipient", recipient)
    return (identity, recipient), created


def read_keys(repo: Repo) -> tuple[Path, str]:
    identity = repo.config("devflow.identity")
    recipient = repo.config("devflow.recipient")
    if identity is None or recipient is None:
        raise DevflowError("本仓库还没有初始化 devflow，先运行 init。")
    return Path(identity), recipient


def identity_problem(identity: Path) -> str | None:
    if identity.is_file():
        return None
    return (
        f"身份文件 {identity} 不存在，无法解密流程分支上的版本，也无法保存新版本。"
        "找回该文件后重试；找不回时，按 references/format.md 的“重建流程”步骤备份并重建。"
    )


def pack(directory: Path) -> bytes:
    buf = io.BytesIO()
    files = sorted(
        path
        for path in directory.rglob("*")
        if path.is_file() and not path.is_symlink() and not any(part.startswith(".") for part in path.relative_to(directory).parts)
    )
    # Fixed metadata makes equal content pack to equal bytes, so save can skip no-op snapshots.
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as archive:
        for path in files:
            data = path.read_bytes()
            info = tarfile.TarInfo(path.relative_to(directory).as_posix())
            info.size, info.mode, info.mtime = len(data), 0o644, 0
            archive.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def fingerprint(packed: bytes) -> str:
    return hashlib.sha256(packed).hexdigest()


def unpack(data: bytes, destination: Path) -> None:
    root = destination.resolve()
    total_bytes = 0
    try:
        # pack() always writes uncompressed PAX tar; mode="r:" refuses transparent decompression bombs.
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
            members = archive.getmembers()
            if len(members) > MAX_SNAPSHOT_MEMBERS:
                raise DevflowError(f"快照条目数超过上限（{MAX_SNAPSHOT_MEMBERS}）。")
            for member in members:
                parts = PurePosixPath(member.name).parts
                invalid_name = (
                    not member.isfile()
                    or not parts
                    or member.name.startswith("/")
                    or ".." in parts
                    or any(part.startswith(".") for part in parts)
                    or "\\" in member.name
                    or ":" in member.name
                )
                target = root if invalid_name else root.joinpath(*parts).resolve()
                if invalid_name or not target.is_relative_to(root) or target == root:
                    raise DevflowError(f"快照中有不允许的条目：{member.name}")
                total_bytes += member.size
                if total_bytes > MAX_SNAPSHOT_BYTES:
                    raise DevflowError(f"快照解压体积超过上限（{MAX_SNAPSHOT_BYTES} 字节）。")
                extracted = archive.extractfile(member)
                if extracted is None:
                    raise DevflowError(f"无法读取快照条目：{member.name}")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(extracted.read())
    except tarfile.TarError as error:
        raise DevflowError(f"快照 tar 数据已损坏：{error}") from error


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
    encrypted = run(["age", "--encrypt", "--recipient", recipient], repo.top, input=packed)
    blob = repo.git("hash-object", "-w", "--stdin", input=encrypted)
    tree = repo.git("mktree", input=f"100644 blob {blob}\t{SNAPSHOT_FILE}\n".encode())
    # UTC keeps the user's time zone out of the branch, like the fixed author keeps their name out.
    now = f"@{int(time.time())} +0000"
    env = {**os.environ, **COMMIT_ENV, "GIT_AUTHOR_DATE": now, "GIT_COMMITTER_DATE": now}
    commit = repo.git("commit-tree", "--no-gpg-sign", tree, *(["-p", parent] if parent else []), "-m", "devflow snapshot", env=env)

    def revert_ref() -> None:
        if tip(repo) != commit:
            return
        if parent is None:
            repo.git("update-ref", "-d", BRANCH, commit)
        else:
            repo.git("update-ref", BRANCH, parent, commit)

    # Git can be interrupted in a committed hook after moving the ref but before returning.
    rollback.callback(revert_ref)
    repo.git("update-ref", BRANCH, commit, parent or "")
    return commit


def _validate_diff_prefix(prefix: str) -> str:
    if not prefix:
        return ""
    if prefix.startswith("/") or prefix.endswith("//") or "\\" in prefix or ":" in prefix or any(ch in prefix for ch in "\r\n\0"):
        raise DevflowError(f"无效的 --prefix：{prefix!r}。请使用相对路径前缀（例如 devflow）。")
    cleaned = prefix.removesuffix("/")
    parts = cleaned.split("/")
    if not cleaned or any(not part or part in (".", "..") or part.startswith(".") for part in parts):
        raise DevflowError(f"无效的 --prefix：{prefix!r}。请使用不含空段、点前缀或相对跳转的相对路径。")
    return cleaned + "/"


def diff_packed(before: bytes, after: bytes, prefix: str = "") -> bytes:
    rel_prefix = _validate_diff_prefix(prefix)
    if before == after:
        return b""

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        git_dir = tmp_path / "repo.git"
        git_dir.mkdir(mode=0o700)
        diff_env = {
            k: v
            for k, v in os.environ.items()
            if k not in REPO_OVERRIDES
            and k not in ("GIT_DEFAULT_HASH", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_DIFF_OPTS", "GIT_EXTERNAL_DIFF", "GIT_PAGER")
        }
        diff_env.update(
            HOME=str(tmp_path),
            XDG_CONFIG_HOME=str(tmp_path),
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_CONFIG_NOSYSTEM="1",
            GIT_ATTR_NOSYSTEM="1",
            GIT_TEMPLATE_DIR="",
        )
        run(["git", "init", "--bare", "-q", "--template="], git_dir, env=diff_env)
        empty_tree = os.fsdecode(run(["git", "--git-dir", str(git_dir), "mktree"], git_dir, input=b"", env=diff_env).removesuffix(b"\n"))

        def build_tree(name: str, packed: bytes) -> str:
            if not packed:
                return empty_tree
            work = tmp_path / name
            work.mkdir(mode=0o700)
            unpack(packed, work)
            run(["git", "--git-dir", str(git_dir), "read-tree", "--empty"], git_dir, env=diff_env)
            run(
                ["git", "-c", "core.autocrlf=false", "-c", "core.safecrlf=false", "--git-dir", str(git_dir), "--work-tree", str(work), "add", "-f", "-A"],
                work,
                env=diff_env,
            )
            return os.fsdecode(run(["git", "--git-dir", str(git_dir), "write-tree"], git_dir, env=diff_env).removesuffix(b"\n"))

        tree_before = build_tree("before", before)
        tree_after = build_tree("after", after)
        return run(
            [
                "git",
                "-c",
                "core.autocrlf=false",
                "--git-dir",
                str(git_dir),
                "diff",
                "--no-ext-diff",
                "--no-textconv",
                "--no-color",
                "--no-renames",
                f"--src-prefix=a/{rel_prefix}",
                f"--dst-prefix=b/{rel_prefix}",
                tree_before,
                tree_after,
                "--",
            ],
            git_dir,
            env=diff_env,
        )


def history(repo: Repo) -> tuple[int, str] | None:
    if tip(repo) is None:
        return None
    count = int(repo.git("rev-list", "--count", BRANCH))
    saved_at = repo.git("log", "-1", "--format=%cd", "--date=format-local:%Y-%m-%d %H:%M", BRANCH)
    return count, saved_at
