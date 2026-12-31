from __future__ import annotations

import os
import shlex
import tempfile
from contextlib import ExitStack
from pathlib import Path

from .storage import DATA_DIR, ENTRY_FILE, DevflowError, Repo

CONFIG_KEY = "devflow.pointer"
DEFAULT_TARGETS = "devflow.syncDefault"
BEGIN = "<!-- devflow:begin -->"
END = "<!-- devflow:end -->"
# The same text serves a user-level file and a project file: it resolves the
# git common directory at read time, so it also works in every linked worktree.
BLOCK = (
    f"{BEGIN}\n## 项目开发流程\n\n"
    "在 git 仓库中开始处理任务之前，运行 `git rev-parse --path-format=absolute --git-common-dir`。"
    f"如果输出的目录下存在 `{DATA_DIR}/{ENTRY_FILE}`，完整阅读该文件，并按它的要求处理任务。"
    f"该文件只存在于本机，不要把其中的内容写进仓库中被跟踪的文件。\n{END}\n"
)


def block_state(text_or_path: Path | str) -> str:
    if isinstance(text_or_path, Path):
        text = text_or_path.read_text(encoding="utf-8") if text_or_path.is_file() else ""
    else:
        text = text_or_path
    if BEGIN not in text and END not in text:
        return "missing"
    if text.count(BEGIN) != 1 or text.count(END) != 1 or text.index(END) < text.index(BEGIN):
        return "ambiguous"
    return "current" if BLOCK in text.replace("\r\n", "\n") else "outdated"


def _is_git(repo: Repo, path: Path) -> bool:
    return path.is_relative_to(repo.common_dir.resolve()) or ".git" in (part.casefold() for part in path.parts)


def _repo_files(repo: Repo) -> tuple[list[Path], list[Path]]:
    top = repo.top.resolve()
    candidates = [top / "AGENTS.md", *(path for path in (top / "CLAUDE.md", top / ".claude/CLAUDE.md") if path.is_file())]
    files: list[Path] = []
    blocked: list[Path] = []
    for path in dict.fromkeys(candidate.resolve() for candidate in candidates):
        if not path.is_relative_to(top) or _is_git(repo, path):
            blocked.append(path)
        else:
            files.append(path)
    return files, blocked


def recorded(repo: Repo) -> tuple[dict[Path, str], list[str]]:
    files = {
        repo.top / value: f"sync --file {shlex.quote(str(repo.top / value))}"
        for value in repo.config(CONFIG_KEY, all_values=True)
    }
    if repo.config(DEFAULT_TARGETS) != "true":
        return files, []
    defaults, blocked = _repo_files(repo)
    files.update(dict.fromkeys(defaults, "sync"))
    warnings = [
        f"默认说明文件指向工作树以外或 Git 内部的路径 {path}。请修正链接。工作树外的说明文件可用 --file 显式指定。"
        for path in blocked
        if path not in files
    ]
    return files, warnings


def _insert_or_replace_block(text: str, state: str) -> str:
    newline = "\r\n" if text.partition("\n")[0].endswith("\r") else "\n"
    block = BLOCK.replace("\n", newline)
    if state == "missing":
        if not text:
            separator = ""
        elif text.endswith("\n"):
            separator = newline
        else:
            separator = newline * 2
        return text + separator + block
    after = text[text.index(END) + len(END) :]
    trimmed = after.removeprefix("\r\n") if after.startswith("\r\n") else after.removeprefix("\n")
    return text[: text.index(BEGIN)] + block + trimmed


def _escape_gitignore_pattern(rel_posix: str) -> str:
    escaped = "".join(f"\\{ch}" if ch in "\\*?[]" else ch for ch in rel_posix)
    stripped = escaped.rstrip(" ")
    if len(stripped) < len(escaped):
        escaped = stripped + "\\ " * (len(escaped) - len(stripped))
    return "/" + escaped


def _atomic_write_bytes(path: Path, data: bytes, mode: int | None) -> None:
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".devflow-exclude-")
    tmp_path = Path(tmp_name)
    try:
        try:
            target_mode = 0o644 if mode is None else mode
            if hasattr(os, "fchmod"):
                os.fchmod(fd, target_mode)
            else:
                os.chmod(tmp_path, target_mode)
            stream = os.fdopen(fd, "wb")
        except BaseException:
            os.close(fd)
            raise
        with stream:
            stream.write(data)
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _resolve_exclude_target(repo: Repo, target_file: Path) -> tuple[Path, str]:
    top = repo.top.resolve()
    raw = target_file.expanduser()
    cur = Path(raw.anchor) if raw.is_absolute() else Path.cwd().resolve()
    inside = cur.is_relative_to(top)
    parts = raw.parts[1:] if raw.is_absolute() else raw.parts
    for part in parts:
        if part in ("", "."):
            continue
        if part == "..":
            cur = cur.parent
        else:
            cur = cur / part
            if inside and cur.is_symlink():
                raise DevflowError(f"--exclude 不允许符号链接：{target_file}")
            if not inside and cur.exists() and not cur.is_symlink() and cur.resolve() == top:
                cur = top
                inside = True
        if inside and not cur.is_relative_to(top):
            inside = False
    if not cur.is_relative_to(top):
        raise DevflowError(f"--exclude 只能用于当前工作树内的未跟踪文件：{target_file}")
    rel = cur.relative_to(top)
    if rel == Path(".") or not rel.parts:
        raise DevflowError("--exclude 不能指向工作树根目录。")
    if cur.is_dir():
        raise DevflowError(f"--exclude 目标是目录，不是文件：{target_file}")
    if _is_git(repo, cur):
        raise DevflowError(f"不能将指引块写入 Git 内部路径：{cur}")
    anc = top
    for part in rel.parts[:-1]:
        anc = anc / part
        git_marker = anc / ".git"
        if git_marker.exists() or git_marker.is_symlink():
            raise DevflowError(f"--exclude 不能指向子模块或嵌套 Git 仓库内的路径：{target_file}")
    rel_posix = rel.as_posix()
    if "\n" in rel_posix or "\r" in rel_posix:
        raise DevflowError("--exclude 目标文件名不能包含换行符。")
    if repo.git_opt("ls-files", "--error-unmatch", "--", rel_posix) is not None:
        raise DevflowError(f"{rel_posix} 已受 Git 跟踪，不能加入本地排除列表。")
    return cur, rel_posix


def _ensure_local_exclude(repo: Repo, rel_posix: str, rollback: ExitStack) -> None:
    if repo.git_opt("check-ignore", "--quiet", "--no-index", "--", rel_posix) is not None:
        return
    exclude_dir = repo.common_dir / "info"
    if exclude_dir.is_symlink():
        raise DevflowError(f"本地排除目录是符号链接：{exclude_dir}")
    exclude_dir.mkdir(parents=True, exist_ok=True)
    exclude_file = exclude_dir / "exclude"
    if exclude_file.is_symlink():
        raise DevflowError(f"本地排除文件是符号链接：{exclude_file}")
    existed = exclude_file.exists()
    existing = exclude_file.read_bytes() if existed else b""
    mode = exclude_file.stat().st_mode & 0o777 if existed else None
    pattern = _escape_gitignore_pattern(rel_posix).encode("utf-8")
    sep = b"" if not existing or existing.endswith(b"\n") else b"\n"
    _atomic_write_bytes(exclude_file, existing + sep + pattern + b"\n", mode)

    def revert_exclude() -> None:
        if existed:
            _atomic_write_bytes(exclude_file, existing, mode)
        else:
            exclude_file.unlink(missing_ok=True)

    rollback.callback(revert_exclude)
    if repo.git_opt("check-ignore", "--quiet", "--no-index", "--", rel_posix) is None:
        raise DevflowError(f"写入 {exclude_file} 后 Git 仍未忽略 {rel_posix}（可能被仓库 .gitignore 反选覆盖）。")


def sync(repo: Repo, target_file: Path | None, *, exclude: bool = False) -> list[tuple[Path, bool]]:
    exclude_rel: str | None = None
    if exclude and target_file is None:
        raise DevflowError("--exclude 只能与 --file 一起使用。")
    if target_file is None:
        files, blocked = _repo_files(repo)
        if blocked:
            raise DevflowError(f"默认说明文件指向工作树以外或 Git 内部的路径 {blocked[0]}。请修正链接。工作树外的说明文件可用 --file 显式指定。")
    elif exclude:
        target, exclude_rel = _resolve_exclude_target(repo, target_file)
        files = [target]
    else:
        target = target_file.expanduser().resolve()
        if _is_git(repo, target):
            raise DevflowError(f"不能将指引块写入 Git 内部路径：{target}")
        files = [target]

    plans: list[tuple[Path, str | None]] = []
    for path in files:
        text = path.read_bytes().decode("utf-8") if path.exists() else ""
        state = block_state(text)
        if state == "ambiguous":
            raise DevflowError(f"{path} 中的 devflow 标记重复、缺失或顺序不对，先手动修正。")
        plans.append((path, None if state == "current" else _insert_or_replace_block(text, state)))

    top = repo.top.resolve()
    results: list[tuple[Path, bool]] = []
    with ExitStack() as rollback:
        if exclude_rel is not None:
            _ensure_local_exclude(repo, exclude_rel, rollback)
        for path, updated in plans:
            if updated is not None:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(updated, encoding="utf-8", newline="")
            if target_file is not None:
                # A file inside the worktree is stored relative to it, so each linked worktree checks its own copy.
                value = path.relative_to(top).as_posix() if path.is_relative_to(top) else str(path)
                if value not in repo.config(CONFIG_KEY, all_values=True):
                    repo.git("config", "--local", "--add", CONFIG_KEY, value)
            results.append((path, updated is not None))
        if target_file is None:
            repo.git("config", "--local", DEFAULT_TARGETS, "true")
        rollback.pop_all()
    return results
