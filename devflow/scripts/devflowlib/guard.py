from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from .gitrepo import DevflowError, Repo
from .skillfiles import ASSETS

GUARD_SCRIPT = ASSETS / "pre-push"
MARKER = "devflow pre-push guard"
CHAINED = "pre-push.devflow-chained"


@dataclass(frozen=True)
class GuardState:
    installed: bool
    hook: Path
    reason: str | None


def _hook(repo: Repo) -> Path:
    hooks = repo.git("rev-parse", "--path-format=absolute", "--git-path", "hooks")
    return Path(hooks) / "pre-push"


def _is_guard(path: Path) -> bool:
    return path.is_file() and MARKER in path.read_text(encoding="utf-8", errors="replace")


def _outside_reason(repo: Repo, hook: Path) -> str | None:
    # A hooks directory outside .git is tracked by the project or shared by other repositories.
    if hook.parent.is_relative_to(repo.common_dir):
        return None
    return (
        f"core.hooksPath 指向 {hook.parent}，不在本仓库的 git 目录内。"
        f"在该目录的 pre-push 钩子开头调用 {repo.data_dir / 'pre-push-guard'}，"
        "或者取消 core.hooksPath 后重新运行 init。"
    )


def install(repo: Repo) -> GuardState:
    repo.data_dir.mkdir(parents=True, exist_ok=True)
    copy = repo.data_dir / "pre-push-guard"
    shutil.copyfile(GUARD_SCRIPT, copy)
    copy.chmod(0o755)

    hook = _hook(repo)
    reason = _outside_reason(repo, hook)
    if reason is not None:
        return GuardState(installed=False, hook=hook, reason=reason)
    hook.parent.mkdir(parents=True, exist_ok=True)
    if hook.exists() and not _is_guard(hook):
        chained = hook.with_name(CHAINED)
        if chained.exists():
            raise DevflowError(f"{hook} 和 {chained} 同时存在，无法判断该保留哪个钩子。")
        hook.rename(chained)
    shutil.copyfile(GUARD_SCRIPT, hook)
    hook.chmod(0o755)
    return GuardState(installed=True, hook=hook, reason=None)


def state(repo: Repo) -> GuardState:
    hook = _hook(repo)
    if _is_guard(hook):
        return GuardState(installed=True, hook=hook, reason=None)
    reason = _outside_reason(repo, hook) or f"{hook} 不是 devflow 的推送保护钩子，运行 guard 命令重新安装。"
    return GuardState(installed=False, hook=hook, reason=reason)
