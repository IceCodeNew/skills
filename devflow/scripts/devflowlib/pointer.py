from __future__ import annotations

import shlex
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


def sync(repo: Repo, target_file: Path | None) -> list[tuple[Path, bool]]:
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
