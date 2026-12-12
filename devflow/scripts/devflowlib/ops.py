from __future__ import annotations

import hashlib
import shutil
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from tempfile import TemporaryDirectory

from . import guard, pointer, store, templates, workflow
from .skillfiles import CLI, FORMAT_REFERENCE
from .entry import render_entry
from .gitrepo import BRANCH_NAME, DevflowError, Repo


class SaveStatus(str, Enum):
    SAVED = "saved"
    UNCHANGED = "unchanged"
    INVALID = "invalid"


@dataclass(frozen=True)
class SaveResult:
    status: SaveStatus
    problems: list[str]


@dataclass(frozen=True)
class InitResult:
    guard: guard.GuardState
    identity: Path
    created_identity: bool


def published_path(repo: Repo, packed: bytes) -> Path:
    return repo.data_dir / "published" / hashlib.sha256(packed).hexdigest()


def expected_entry(repo: Repo, published: Path) -> str:
    flow = workflow.load_flow(published)
    return render_entry(published, repo.workflow_dir, repo.entry_file, flow, CLI, FORMAT_REFERENCE)


def entry_matches(repo: Repo) -> bool:
    packed = store.pack(repo.workflow_dir)
    published = published_path(repo, packed)
    return (
        published.is_dir()
        and store.pack(published) == packed
        and repo.entry_file.is_file()
        and repo.entry_file.read_text(encoding="utf-8") == expected_entry(repo, published)
    )


def save(repo: Repo) -> SaveResult:
    if not repo.workflow_dir.is_dir():
        raise DevflowError("没有流程工作副本。先运行 init 或 load。")
    packed = store.pack(repo.workflow_dir)
    published = published_path(repo, packed)
    with TemporaryDirectory(dir=repo.data_dir) as tmp:
        candidate = Path(tmp) / "workflow"
        store.unpack(packed, candidate)
        found = [error.replace(str(candidate), str(repo.workflow_dir)) for error in workflow.problems(candidate)]
        if found:
            return SaveResult(status=SaveStatus.INVALID, problems=found)
        keys = store.read_keys(repo)
        store.require_identity(keys)
        parent = store.tip(repo)
        previous = store.read_snapshot(repo, parent, keys) if parent else None
        changed = previous != packed
        if changed:
            store.write_snapshot(repo, packed, keys, parent)
        published.parent.mkdir(mode=0o700, exist_ok=True)
        if published.is_dir() and store.pack(published) != packed:
            published.rename(Path(tmp) / "damaged")
        if not published.exists():
            candidate.rename(published)
        staging = Path(tmp) / "entry"
        staging.write_text(expected_entry(repo, published), encoding="utf-8")
        staging.replace(repo.entry_file)
        if changed and previous is not None:
            retired = published_path(repo, previous)
            if retired.is_dir():
                retired.rename(Path(tmp) / "retired")
    return SaveResult(status=SaveStatus.SAVED if changed else SaveStatus.UNCHANGED, problems=[])


def init(repo: Repo, identity: Path) -> InitResult:
    store.require_age()
    if store.tip(repo) is not None:
        raise DevflowError(f"本仓库已经有流程分支 {BRANCH_NAME}。修改流程用 serve 或 save，恢复工作副本用 load。")
    if repo.workflow_dir.exists():
        raise DevflowError(f"{repo.workflow_dir} 已存在，但流程分支不存在。确认其中没有需要的内容后删除它，再运行 init。")
    keys, created = store.create_keys(repo, identity)
    guard_state = guard.install(repo)
    templates.install_template(repo.workflow_dir)
    try:
        result = save(repo)
    except DevflowError:
        shutil.rmtree(repo.workflow_dir)
        raise
    if result.status != SaveStatus.SAVED:
        shutil.rmtree(repo.workflow_dir)
        raise DevflowError("模板未通过校验：" + "；".join(result.problems))
    return InitResult(guard=guard_state, identity=keys.identity, created_identity=created)


def has_unsaved_changes(repo: Repo) -> bool:
    parent = store.tip(repo)
    if parent is None or not repo.workflow_dir.is_dir():
        return False
    keys = store.read_keys(repo)
    return store.pack(repo.workflow_dir) != store.read_snapshot(repo, parent, keys)


def load(repo: Repo, rev: str, force: bool) -> SaveResult:
    keys = store.read_keys(repo)
    commit = store.resolve(repo, rev)
    if not force and has_unsaved_changes(repo):
        raise DevflowError("工作副本中有未保存的修改。先运行 save 保存，或者加 --force 丢弃这些修改。")
    staging = repo.data_dir / "workflow.loading"
    if staging.exists():
        shutil.rmtree(staging)
    store.unpack(store.read_snapshot(repo, commit, keys), staging)
    if repo.workflow_dir.exists():
        shutil.rmtree(repo.workflow_dir)
    staging.rename(repo.workflow_dir)
    return save(repo)


def status(repo: Repo) -> list[str]:
    lines = [f"仓库：{repo.top}"]
    history = store.history(repo)
    if history is None:
        lines.append("流程分支：不存在。运行 init 初始化。")
        return lines
    keys = store.read_keys(repo)
    lines.append(f"流程分支：{BRANCH_NAME}，共 {history.count} 个版本，最近保存于 {history.last_saved}")
    found = workflow.problems(repo.workflow_dir) if repo.workflow_dir.is_dir() else []
    identity_problem = store.identity_problem(keys)
    if not repo.workflow_dir.is_dir():
        lines.append(f"工作副本：{repo.workflow_dir} 不存在。运行 load 恢复。")
    elif identity_problem is not None:
        lines.append(f"工作副本：{repo.workflow_dir}，缺少身份文件，无法与流程分支比较")
    elif has_unsaved_changes(repo):
        lines.append(f"工作副本：{repo.workflow_dir}，有未保存的修改。运行 save 保存。")
    else:
        lines.append(f"工作副本：{repo.workflow_dir}，与流程分支一致")
    entry_stale = (
        repo.workflow_dir.is_dir()
        and not found
        and not entry_matches(repo)
    )
    if entry_stale:
        lines.append(
            f"入口文件：{repo.entry_file}，与流程目录不一致，可能被手动修改过，或者技能目录移动过。运行 save 重新生成。"
        )
    else:
        lines.append(f"入口文件：{repo.entry_file}")
    files = pointer.recorded(repo)
    if not files:
        lines.append("指引块：还没有写入任何说明文件。运行 sync 写入。")
    states = {
        "current": "已写入",
        "outdated": "指引块已过时，运行 sync 更新",
        "missing": "缺少指引块，运行 sync 重新写入",
    }
    for path in files:
        lines.append(f"指引块：{path}（{states[pointer.block_state(path)]}）")
    state = guard.state(repo)
    if state.installed is None:
        lines.append(f"推送保护：{state.reason}")
    elif state.installed:
        lines.append(f"推送保护：已安装（{state.hook}）")
    else:
        lines.append(f"推送保护：未安装。{state.reason}")
        found.append(f"推送保护未安装：{state.reason}")
    lines.append(f"加密：age，身份文件 {keys.identity}")
    if identity_problem is not None:
        found.append(identity_problem)
    lines.append("问题：无" if not found else "问题：")
    lines += [f"- {problem}" for problem in found]
    return lines
