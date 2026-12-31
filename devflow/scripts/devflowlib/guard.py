from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory

from .storage import ASSETS, BRANCH, DevflowError, Repo, run

MARKER = b"#!/bin/sh\n# devflow pre-push guard:"
CHAINED = "pre-push.devflow-chained"


def _guard_script() -> bytes:
    return (ASSETS / "pre-push").read_text(encoding="utf-8").replace("@GUARDED_REF@", BRANCH).encode("utf-8")


def _hook_path(cwd: Path) -> Path:
    hooks_dir = Path(os.fsdecode(run(["git", "rev-parse", "--path-format=absolute", "--git-path", "hooks"], cwd).removesuffix(b"\n")))
    return hooks_dir / "pre-push"


def _is_regular_executable(path: Path) -> bool:
    return not path.is_symlink() and path.is_file() and os.access(path, os.X_OK)


def _outside(repo: Repo, hook: Path) -> str | None:
    # A hooks directory outside .git is tracked by the project or shared by other repositories.
    if hook.parent.resolve().is_relative_to(repo.common_dir.resolve()):
        return None
    return f"core.hooksPath 指向 {hook.parent}，不在本仓库的 git 目录内。保留现有钩子配置，按 references/hooks.md 接入并检查保护。"


def _write_guard(path: Path, script: bytes, *, chain: bool) -> None:
    if path.is_symlink():
        raise DevflowError(f"{path} 是符号链接。请先核对实际钩子，按 references/hooks.md 接入保护。")
    with TemporaryDirectory(dir=path.parent) as tmp:
        replacement = Path(tmp) / "pre-push"
        replacement.write_bytes(script)
        replacement.chmod(0o755)
        if not chain or not path.exists() or path.read_bytes().startswith(MARKER):
            replacement.replace(path)
            return
        chained = path.with_name(CHAINED)
        # Keep the original executable in place until the atomic replacement succeeds.
        try:
            chained.hardlink_to(path)
        except FileExistsError as error:
            raise DevflowError(f"{path} 和 {chained} 同时存在，无法判断该保留哪个钩子。") from error
        try:
            replacement.replace(path)
        except OSError:
            chained.unlink()
            raise


def install(repo: Repo) -> tuple[bool, Path, str | None]:
    hook = _hook_path(repo.top)
    script = _guard_script()
    try:
        repo.data_dir.mkdir(parents=True, exist_ok=True)
        _write_guard(repo.data_dir / "pre-push-guard", script, chain=False)
        if not _outside(repo, hook):
            hook.parent.mkdir(parents=True, exist_ok=True)
            _write_guard(hook, script, chain=True)
    except OSError as error:
        raise DevflowError(f"安装推送保护失败：{error}") from error
    return state(repo)


def state(repo: Repo) -> tuple[bool, Path, str | None]:
    # Before Git 2.36 worktree list only supported newline-delimited porcelain.
    listing, sep = repo.git_opt("worktree", "list", "--porcelain", "-z"), b"\0"
    if listing is None:
        listing, sep = run(["git", "worktree", "list", "--porcelain"], repo.top), b"\n"
        known = (b"worktree ", b"HEAD ", b"branch ", b"detached", b"bare", b"locked", b"prunable")
        if any(field and not field.startswith(known) for field in listing.split(sep)):
            raise DevflowError("无法安全识别工作树路径。请用 Git 2.36 或更新版本检查推送保护。")
    roots = [repo.top]
    for record in listing.split(sep * 2):
        first = record.split(sep, 1)[0]
        if first.startswith(b"worktree "):
            top = Path(os.fsdecode(first[9:]))
            if sep == b"\n" and not top.is_dir():
                raise DevflowError("无法确认工作树路径。请用 Git 2.36 或更新版本检查推送保护。")
            if top != repo.top and top.is_dir():
                roots.append(top)
    expected = _guard_script()
    helper = repo.data_dir / "pre-push-guard"
    helper_ok = _is_regular_executable(helper) and helper.read_bytes() == expected
    wrapper = (ASSETS / "pre-push-wrapper").read_bytes()
    external: list[str] = []
    missing_external: list[Path] = []
    missing_internal: list[Path] = []
    hooks = dict.fromkeys(_hook_path(root) for root in roots)
    for hook in hooks:
        if _outside(repo, hook) is not None:
            if not (_is_regular_executable(hook) and hook.read_bytes().startswith(wrapper)):
                missing_external.append(hook)
            else:
                external.append(str(hook))
        elif not _is_regular_executable(hook) or hook.read_bytes() != expected:
            missing_internal.append(hook)
    helper_missing = bool(external or missing_external) and not helper_ok
    if missing_external or missing_internal or helper_missing:
        reasons: list[str] = []
        if missing_external:
            if len(missing_external) == 1:
                reasons.append(_outside(repo, missing_external[0]) or "")
            else:
                joined = "、".join(str(hook) for hook in missing_external)
                reasons.append(f"以下 {len(missing_external)} 个外部钩子未接入推送保护：{joined}。保留现有 core.hooksPath，按 references/hooks.md 逐一接入并检查保护。")
        if helper_missing:
            reasons.append(f"本机保护脚本 {helper} 缺失、不可执行或内容不符。运行 guard 命令重新安装。")
        if missing_internal:
            joined = "、".join(str(hook) for hook in missing_internal)
            reasons.append(f"{joined} 缺失、不可执行或内容不符。运行 guard 命令重新安装。")
        first_bad = missing_external[0] if missing_external else (Path(external[0]) if helper_missing else missing_internal[0])
        return False, first_bad, "；".join(reasons)
    note = "外部管理：" + "、".join(external) if external else None
    return True, next(iter(hooks)), note
