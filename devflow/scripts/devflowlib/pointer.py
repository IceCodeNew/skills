from __future__ import annotations

from pathlib import Path

from .gitrepo import DATA_DIR, ENTRY_FILE, DevflowError, Repo

CONFIG_KEY = "devflow.pointer"
BEGIN = "<!-- devflow:begin -->"
END = "<!-- devflow:end -->"
# The same text serves a user-level file and a project file: it resolves the
# git common directory at read time, so it also works in every linked worktree.
BODY = (
    "## 项目开发流程\n"
    "\n"
    "在 git 仓库中开始处理任务之前，运行 `git rev-parse --path-format=absolute --git-common-dir`。"
    f"如果输出的目录下存在 `{DATA_DIR}/{ENTRY_FILE}`，完整阅读该文件，并按它的要求处理任务。"
    "该文件只存在于本机，不要把其中的内容写进仓库中被跟踪的文件。\n"
)


BLOCK = f"{BEGIN}\n{BODY}{END}\n"


def block_state(path: Path) -> str:
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    if BLOCK in text:
        return "current"
    if BEGIN in text and END in text:
        return "outdated"
    return "missing"


def repository_files(repo: Repo) -> list[Path]:
    top = repo.top.resolve()
    targets = [top / "AGENTS.md"]
    targets.extend(path for path in (top / "CLAUDE.md", top / ".claude/CLAUDE.md") if path.is_file())
    resolved = list(dict.fromkeys(path.resolve() for path in targets))
    for path in resolved:
        if not path.is_relative_to(top) or path.is_relative_to(repo.common_dir):
            raise DevflowError(f"默认说明文件指向工作树以外或 Git 内部的路径 {path}。请核对后用 --file 指定目标。")
    return resolved


def record(repo: Repo, path: Path) -> None:
    top = repo.top.resolve()
    # A file inside the worktree is stored relative to it, so each linked worktree checks its own copy.
    value = path.relative_to(top).as_posix() if path.is_relative_to(top) else str(path)
    if value not in repo.config_all(CONFIG_KEY):
        repo.git("config", "--local", "--add", CONFIG_KEY, value)


def recorded(repo: Repo) -> list[Path]:
    return [repo.top / value for value in repo.config_all(CONFIG_KEY)]


def sync_pointer(path: Path) -> str:
    block = BLOCK
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    start, end = text.find(BEGIN), text.find(END)
    if start == -1 and end == -1:
        separator = "" if not text else ("\n" if text.endswith("\n") else "\n\n")
        updated = text + separator + block
    elif start != -1 and end > start:
        after = text[end + len(END):]
        updated = text[:start] + block + after.removeprefix("\n")
    else:
        raise DevflowError(f"{path} 中的 devflow 标记不成对，先手动修正。")
    if updated == text:
        return "unchanged"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(updated, encoding="utf-8")
    return "written"
