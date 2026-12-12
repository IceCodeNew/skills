from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .gitrepo import BRANCH, DevflowError, Repo
from .skillfiles import ASSETS

GUARD_SCRIPT = ASSETS / "pre-push"
MARKER = "devflow pre-push guard"
CHAINED = "pre-push.devflow-chained"
GUARDED_REF = "@GUARDED_REF@"


@dataclass(frozen=True)
class GuardState:
    installed: bool | None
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
        "按 SKILL.md 的外部钩子说明接入并检查保护，"
        "或者取消 core.hooksPath 后重新运行 guard。"
    )


def _write_guard(path: Path) -> None:
    path.write_text(GUARD_SCRIPT.read_text(encoding="utf-8").replace(GUARDED_REF, BRANCH), encoding="utf-8")
    path.chmod(0o755)


def install(repo: Repo) -> GuardState:
    repo.data_dir.mkdir(parents=True, exist_ok=True)
    _write_guard(repo.data_dir / "pre-push-guard")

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
    _write_guard(hook)
    return GuardState(installed=True, hook=hook, reason=None)


def state(repo: Repo) -> GuardState:
    hook = _hook(repo)
    if _is_guard(hook) and os.access(hook, os.X_OK):
        return GuardState(installed=True, hook=hook, reason=None)
    if _outside_reason(repo, hook) and hook.is_file() and os.access(hook, os.X_OK):
        return GuardState(installed=None, hook=hook, reason=f"外部管理（{hook}），请按 SKILL.md 验证推送保护。")
    reason = _outside_reason(repo, hook) or f"{hook} 缺失、不可执行或内容不符。运行 guard 命令重新安装。"
    return GuardState(installed=False, hook=hook, reason=reason)
