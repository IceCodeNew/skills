from __future__ import annotations

import shlex
from contextlib import ExitStack
from pathlib import Path

from .storage import DATA_DIR, ENTRY_FILE, DevflowError, Repo, atomic_write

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


def _ensure_local_exclude(repo: Repo, target_file: Path, rollback: ExitStack) -> Path:
    top, raw = repo.top.resolve(), target_file.expanduser()
    cur = Path(raw.anchor) if raw.is_absolute() else Path.cwd().resolve()
    inside = cur.is_relative_to(top)
    for part in (p for p in (raw.parts[1:] if raw.is_absolute() else raw.parts) if p not in ("", ".")):
        cur = cur.parent if part == ".." else cur / part
        if part != ".." and inside and cur.is_symlink():
            raise DevflowError(f"--exclude 不允许符号链接：{target_file}")
        if part != ".." and not inside and cur.exists() and not cur.is_symlink() and cur.resolve() == top:
            cur, inside = top, True
        inside = inside and cur.is_relative_to(top)
    if not cur.is_relative_to(top) or cur == top or cur.is_dir() or _is_git(repo, cur):
        raise DevflowError(f"--exclude 只能用于当前工作树内的未跟踪文件：{target_file}")
    rel = cur.relative_to(top)
    if any((top.joinpath(*rel.parts[:i]) / ".git").exists() or (top.joinpath(*rel.parts[:i]) / ".git").is_symlink() for i in range(1, len(rel.parts))):
        raise DevflowError(f"--exclude 不能指向子模块或嵌套 Git 仓库内的路径：{target_file}")
    rel_posix = rel.as_posix()
    if "\n" in rel_posix or "\r" in rel_posix or repo.git_opt("ls-files", "--error-unmatch", "--", rel_posix) is not None:
        raise DevflowError(f"{rel_posix} 含非法换行或已受 Git 跟踪，不能加入本地排除列表。")
    if repo.git_opt("check-ignore", "--quiet", "--no-index", "--", rel_posix) is not None:
        return cur
    exclude_dir, exclude_file = repo.common_dir / "info", repo.common_dir / "info/exclude"
    if exclude_dir.is_symlink() or exclude_file.is_symlink():
        raise DevflowError(f"本地排除路径是符号链接：{exclude_file}")
    exclude_dir.mkdir(parents=True, exist_ok=True)
    existed, existing = exclude_file.exists(), exclude_file.read_bytes() if exclude_file.exists() else b""
    mode = (exclude_file.stat().st_mode & 0o777) if existed else 0o644
    esc = "".join(f"\\{c}" if c in "\\*?[]" else c for c in rel_posix)
    pat = "/" + esc.rstrip(" ") + "\\ " * (len(esc) - len(esc.rstrip(" ")))
    atomic_write(exclude_file, existing + (b"" if not existing or existing.endswith(b"\n") else b"\n") + pat.encode("utf-8") + b"\n", mode)
    rollback.callback(lambda: atomic_write(exclude_file, existing, mode) if existed else exclude_file.unlink(missing_ok=True))
    if repo.git_opt("check-ignore", "--quiet", "--no-index", "--", rel_posix) is None:
        raise DevflowError(f"写入 {exclude_file} 后 Git 仍未忽略 {rel_posix}（可能被仓库 .gitignore 反选覆盖）。")
    return cur


def sync(repo: Repo, target_file: Path | None, *, exclude: bool = False) -> list[tuple[Path, bool]]:
    if exclude:
        if target_file is None:
            raise DevflowError("--exclude 只能与 --file 一起使用。")
        with ExitStack() as rollback:
            target = _ensure_local_exclude(repo, target_file, rollback)
            existed = target.exists()
            rollback.callback(lambda: target.unlink(missing_ok=True) if not existed else None)
            results = sync(repo, target)
            rollback.pop_all()
            return results
    if target_file is None:
        files, blocked = _repo_files(repo)
        if blocked:
            raise DevflowError(f"默认说明文件指向工作树以外或 Git 内部的路径 {blocked[0]}。请修正链接。工作树外的说明文件可用 --file 显式指定。")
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
    return results
