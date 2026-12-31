#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import mkdtemp

MIN_PYTHON = (3, 10)
if sys.version_info >= MIN_PYTHON:
    from devflowlib import entry, guard, pointer, server, storage, workflow
    from devflowlib.storage import (
        BRANCH,
        BRANCH_NAME,
        DevflowError,
        Repo,
        find_repo,
    )

POINTER_STATES = {
    "current": "已写入",
    "ambiguous": "指引标记异常，先手动修正",
    "outdated": "指引块已过时，运行 {command} 更新",
    "missing": "缺少指引块，运行 {command} 重新写入",
}


def _cleanup(directory: Path) -> None:
    try:
        shutil.rmtree(directory)
    except OSError as error:
        print(f"未能清理本机明文副本 {directory}：{error}", file=sys.stderr)


@contextmanager
def _staging(repo: Repo) -> Iterator[Path]:
    tmp = Path(mkdtemp(dir=repo.data_dir))
    try:
        yield tmp
    finally:
        _cleanup(tmp)


def _publish(
    repo: Repo,
    packed: bytes,
    keys: tuple[Path, str],
    parent: str | None,
    previous: bytes | None,
    *,
    update_working: bool = False,
) -> tuple[str, list[str]]:
    changed = previous != packed
    with _staging(repo) as tmp:
        candidate = tmp / "workflow"
        storage.unpack(packed, candidate)
        if found := [err.replace(str(candidate), str(repo.workflow_dir)) for err in workflow.problems(candidate)]:
            return "invalid", found
        try:
            with ExitStack() as rollback:
                if update_working:
                    working = tmp / "working"
                    storage.unpack(packed, working)
                    if repo.workflow_dir.exists():
                        backup = repo.workflow_dir.rename(tmp / "previous")
                        rollback.callback(backup.rename, repo.workflow_dir)
                    working.rename(repo.workflow_dir)
                    rollback.callback(repo.workflow_dir.rename, working)
                published = repo.data_dir / "published" / storage.fingerprint(packed)
                published.parent.mkdir(mode=0o700, exist_ok=True)
                if published.is_dir() and storage.pack(published) != packed:
                    damaged = published.rename(candidate.with_name("damaged"))
                    rollback.callback(damaged.rename, published)
                if not published.exists():
                    candidate.rename(published)
                    rollback.callback(published.rename, candidate)
                staged_entry = tmp / "entry"
                staged_entry.write_text(
                    entry.render_entry(published, repo.workflow_dir, repo.entry_file, workflow.load_flow(published)),
                    encoding="utf-8",
                )
                if changed:
                    storage.write_snapshot(repo, packed, keys, parent, rollback)
                staged_entry.replace(repo.entry_file)
                rollback.pop_all()
        except OSError as error:
            raise DevflowError(f"无法发布流程入口：{error}") from error
        if changed and previous is not None and (retired := repo.data_dir / "published" / storage.fingerprint(previous)).is_dir():
            _cleanup(retired)
    return ("saved" if changed else "unchanged"), []


def save_workflow(repo: Repo) -> tuple[str, list[str]]:
    if not repo.workflow_dir.is_dir():
        raise DevflowError("没有流程工作副本。先运行 init 或 load。")
    keys = storage.read_keys(repo)
    if problem := storage.identity_problem(keys[0]):
        raise DevflowError(problem)
    parent = storage.tip(repo)
    previous = storage.read_snapshot(repo, parent, keys) if parent else None
    return _publish(repo, storage.pack(repo.workflow_dir), keys, parent, previous)


def _gate_out(args: argparse.Namespace, status: str, fp: str, reasons: list[str]) -> int:
    allowed = status == "allowed"
    if args.json:
        print(json.dumps(
            {"status": status, "allowed": allowed, "stage": args.stage, "workflow_fingerprint": fp, "reasons": reasons},
            ensure_ascii=False, separators=(",", ":"), allow_nan=False,
        ))
    else:
        print(f"条件门：{status}（stage={args.stage}，fingerprint={fp or '不可用'}）")
        for r in reasons:
            print(f"- {r}")
    return 0 if allowed else (2 if status == "config-error" else 1)


def cmd_gate(repo: Repo, args: argparse.Namespace) -> int:
    current = ""
    try:
        if not repo.workflow_dir.is_dir():
            raise DevflowError("没有流程工作副本。先运行 init 或 load。")
        current = storage.fingerprint(storage.pack(repo.workflow_dir))
        if len(args.fingerprint) != 64 or any(c not in "0123456789abcdef" for c in args.fingerprint):
            return _gate_out(args, "config-error", current, ["--fingerprint 必须是 64 位小写 SHA-256。"])
        if args.fingerprint != current:
            return _gate_out(args, "denied", current, [f"fingerprint 不匹配：期望 {args.fingerprint}，当前 {current}。"])
        if found := workflow.problems(repo.workflow_dir):
            return _gate_out(args, "config-error", current, found)
        stages, _ = workflow.load_flow(repo.workflow_dir)
        stage = next((s for s in stages if s["id"] == args.stage), None)
        if stage is None or not stage["enabled"]:
            raise DevflowError(f"环节 {args.stage} 不存在或已停用。")
        limit = storage.MAX_SNAPSHOT_BYTES
        if args.evidence is not None:
            raw_bytes = args.evidence.encode("utf-8")
        elif args.evidence_file == "-":
            raw_bytes = sys.stdin.buffer.read(limit + 1)
        else:
            with Path(args.evidence_file).open("rb") as stream:
                raw_bytes = stream.read(limit + 1)
        if len(raw_bytes) > limit:
            raise DevflowError("evidence 体积超过上限。")
        evidence = workflow.parse_strict_json(raw_bytes.decode("utf-8"))
        if not isinstance(evidence, dict):
            raise DevflowError("evidence 必须是 JSON 对象。")
        status, reasons = workflow.evaluate_admission(stage, evidence)
        return _gate_out(args, status, current, reasons)
    except (DevflowError, OSError, UnicodeError, json.JSONDecodeError) as error:
        return _gate_out(args, "config-error", current, [str(error)])


def cmd_init(repo: Repo, args: argparse.Namespace) -> int:
    storage.require_age()
    if storage.tip(repo) is not None:
        raise DevflowError(f"本仓库已经有流程分支 {BRANCH_NAME}。修改流程用 serve 或 save，恢复工作副本用 load。")
    if repo.workflow_dir.exists():
        raise DevflowError(f"{repo.workflow_dir} 已存在，但流程分支不存在。确认其中没有需要的内容后删除它，再运行 init。")
    installed, hook, reason = guard.install(repo)
    if not installed:
        raise DevflowError(f"推送保护未安装：{reason}。未创建流程分支。")
    (identity, _), created = storage.create_keys(repo, args.identity)
    with _staging(repo) as tmp, ExitStack() as rollback:
        prepared = tmp / "workflow"
        workflow.install_template(prepared)
        prepared.rename(repo.workflow_dir)
        rollback.callback(repo.workflow_dir.rename, prepared)
        status, problems = save_workflow(repo)
        if status != "saved":
            raise DevflowError("模板未通过校验：" + "；".join(problems))
        rollback.pop_all()
    print(
        f"已用完整模板初始化流程，并加密保存到本地分支 {BRANCH_NAME}。\n"
        f"工作副本：{repo.workflow_dir}\n"
        f"入口文件：{repo.entry_file}\n"
        f"身份文件：{identity}（{'新建' if created else '沿用已有的文件'}）。备份这个文件，不要放进任何仓库；丢失后，流程分支上的历史版本无法解密。\n"
        f"推送保护：已安装（{reason or hook}）"
    )
    return 0


def cmd_save(repo: Repo, args: argparse.Namespace) -> int:
    status, problems = save_workflow(repo)
    if status == "invalid":
        print("未保存。先修正以下问题：\n" + "\n".join(f"- {problem}" for problem in problems))
        return 1
    if status == "unchanged":
        print(f"内容没有变化，已重新生成入口文件 {repo.entry_file}。")
    else:
        print(f"已加密保存新版本到 {BRANCH_NAME}，并更新入口文件 {repo.entry_file}。")
    return 0


def cmd_load(repo: Repo, args: argparse.Namespace) -> int:
    keys = storage.read_keys(repo)
    parent = storage.tip(repo)
    commit = storage.resolve(repo, args.rev)
    packed = storage.read_snapshot(repo, commit, keys)
    protect_edits = not args.force and repo.workflow_dir.is_dir()
    previous: bytes | None = packed
    if commit != parent:
        try:
            previous = storage.read_snapshot(repo, parent, keys)
        except DevflowError as error:
            if protect_edits:
                raise DevflowError("无法核对当前快照。请先备份工作副本，确认后再用 load --force 恢复指定版本。") from error
            previous = None
    if protect_edits:
        for path in repo.workflow_dir.rglob("*"):
            if path.name.startswith(".") or path.is_symlink() or not (path.is_file() or path.is_dir()):
                raise DevflowError(f"{path} 不在快照中。请先移出工作副本，再运行 load。")
        if storage.pack(repo.workflow_dir) != previous:
            raise DevflowError("工作副本中有未保存的修改。先运行 save 保存，或者加 --force 丢弃这些修改。")
    status, problems = _publish(repo, packed, keys, parent, previous, update_working=True)
    if status == "invalid":
        print(f"版本 {args.rev} 未通过校验，工作副本和入口文件没有更新：\n" + "\n".join(f"- {problem}" for problem in problems))
        return 1
    suffix = f"\n恢复的内容已作为新版本保存到 {BRANCH_NAME}。" if status == "saved" else ""
    print(f"已把版本 {args.rev} 恢复到工作副本 {repo.workflow_dir}。{suffix}")
    return 0


def _entry_matches_saved(repo: Repo, saved: bytes | None) -> bool:
    if saved is None or not repo.entry_file.is_file():
        return False
    published = repo.data_dir / "published" / storage.fingerprint(saved)
    if not published.is_dir() or storage.pack(published) != saved:
        return False
    try:
        expected = entry.render_entry(published, repo.workflow_dir, repo.entry_file, workflow.load_flow(published))
    except DevflowError:
        return False
    return repo.entry_file.read_text(encoding="utf-8") == expected


def cmd_status(repo: Repo, args: argparse.Namespace) -> int:
    lines = [f"仓库：{repo.top}"]
    if (hist := storage.history(repo)) is None:
        lines.append("流程分支：不存在。运行 init 初始化。")
        if (repo.data_dir / "pre-push-guard").exists():
            installed, _, reason = guard.state(repo)
            if not installed:
                lines.extend(["问题：", f"- 推送保护未安装：{reason}"])
        print("\n".join(lines))
        return 0
    keys = storage.read_keys(repo)
    found = workflow.problems(repo.workflow_dir) if repo.workflow_dir.is_dir() else []
    id_problem = storage.identity_problem(keys[0])
    saved: bytes | None = None
    if id_problem is None:
        try:
            saved = storage.read_snapshot(repo, BRANCH, keys)
        except DevflowError as error:
            id_problem = f"无法解密或读取快照：{error}"
    if not repo.workflow_dir.is_dir():
        working_note = " 不存在。运行 load 恢复。"
    elif id_problem is not None:
        working_note = "，无法与流程分支比较"
    elif storage.pack(repo.workflow_dir) != saved:
        working_note = "，有未保存的修改。运行 save 保存。"
    else:
        working_note = "，与流程分支一致"
    entry_ok = _entry_matches_saved(repo, saved)
    files, warnings = pointer.recorded(repo)
    found.extend(warnings)
    installed, hook, reason = guard.state(repo)
    if not installed:
        found.append(f"推送保护未安装：{reason}")
    if id_problem is not None:
        found.append(id_problem)
    entry_suffix = "" if saved is None or entry_ok else "，与流程目录不一致，可能被手动修改过，或技能已更新/移动。运行 save 重新生成。"
    guard_line = f"推送保护：已安装（{reason or hook}）" if installed else f"推送保护：未安装。{reason}"
    lines += [
        f"流程分支：{BRANCH_NAME}，共 {hist[0]} 个版本，最近保存于 {hist[1]}",
        f"工作副本：{repo.workflow_dir}{working_note}",
        f"入口文件：{repo.entry_file}{entry_suffix}",
        *(["指引块：还没有写入任何说明文件。运行 sync 写入。"] if not files and not warnings else []),
        *(f"指引块：{path}（{POINTER_STATES[pointer.block_state(path)].format(command=command)}）" for path, command in files.items()),
        guard_line,
        f"加密：age，身份文件 {keys[0]}",
        "问题：无" if not found else "问题：",
        *(f"- {problem}" for problem in found),
    ]
    print("\n".join(lines))
    return 0


def _load_packed(repo: Repo, ref: str) -> bytes:
    if ref == "empty":
        return b""
    if ref == "template":
        return storage.pack(storage.ASSETS / "template")
    if ref == "working":
        if not repo.workflow_dir.is_dir():
            raise DevflowError("没有流程工作副本。先运行 init 或 load。")
        return storage.pack(repo.workflow_dir)
    keys = storage.read_keys(repo)
    commit = storage.resolve(repo, ref)
    return storage.read_snapshot(repo, commit, keys)


def cmd_diff(repo: Repo, args: argparse.Namespace) -> int:
    if args.output is not None:
        target = storage.ensure_outside_git(repo, args.output, "输出文件", reject_symlink=True)
        if target.is_dir():
            raise DevflowError(f"输出路径 {target} 是目录，不是文件。")
    before = _load_packed(repo, args.from_ref)
    after = _load_packed(repo, args.to_ref)
    patch = storage.diff_packed(before, after, prefix=args.prefix)
    if args.output is not None:
        dest = storage.write_private_file(repo, args.output, patch)
        print(f"已将差异补丁写入 {dest}（{len(patch)} 字节）。")
    elif patch:
        sys.stdout.buffer.write(patch)
        sys.stdout.buffer.flush()
    return 0


def cmd_add_stage(repo: Repo, args: argparse.Namespace) -> int:
    if not repo.workflow_dir.is_dir():
        raise DevflowError("没有流程工作副本。先运行 init 或 load。")
    flow_path = repo.workflow_dir / workflow.FLOW_FILE
    original_flow = flow_path.read_bytes() if flow_path.is_file() else None
    with ExitStack() as rollback:
        doc, created_doc, created_dir = workflow.add_stage(
            repo.workflow_dir,
            args.id,
            args.title,
            summary=args.summary,
            before=args.before,
            after=args.after,
            enabled=not args.disabled,
            confirm=args.confirm,
            on_failure=args.on_failure,
            route_ids=args.route or None,
        )

        def undo() -> None:
            if original_flow is not None:
                flow_path.write_bytes(original_flow)
            if created_doc and doc.is_file():
                doc.unlink()
            if created_dir:
                try:
                    doc.parent.rmdir()
                except OSError:
                    pass

        rollback.callback(undo)
        status, problems = save_workflow(repo)
        if status == "invalid":
            print("未添加环节。先修正以下问题：\n" + "\n".join(f"- {problem}" for problem in problems))
            return 1
        rollback.pop_all()
    print(f"已新增环节 {args.id}（{args.title}），说明文件：{doc}，并已保存至 {BRANCH_NAME}。")
    return 0


def _dispatch(repo: Repo, args: argparse.Namespace) -> int:
    handlers = {
        "init": cmd_init,
        "status": cmd_status,
        "save": cmd_save,
        "load": cmd_load,
        "diff": cmd_diff,
        "add-stage": cmd_add_stage,
    }
    if args.command in handlers:
        return handlers[args.command](repo, args)
    if args.command == "serve":
        server.serve(repo, args.port, save_workflow)
        return 0
    if args.command == "gate":
        return cmd_gate(repo, args)
    if args.command == "guard":
        installed, hook, reason = guard.install(repo)
        print(f"推送保护：已安装（{reason or hook}）" if installed else f"推送保护：未安装。{reason}")
        return 0 if installed else 1
    if args.command == "sync":
        for path, changed in pointer.sync(repo, args.file, exclude=args.exclude):
            print(f"已在 {path} 中写入读取流程的指引。" if changed else f"{path} 中已有读取流程的指引，没有修改。")
        return 0
    if args.command == "add-plugin":
        stage_id = None if args.shared else args.stage
        path = workflow.add_plugin_from_template(repo.workflow_dir, stage_id, args.template)
        count = workflow.placeholders(path)
        next_step = f"插件中有 {count} 处待填写的内容（{{{{…}}}}）。填完后运行 save。" if count else "运行 save 使插件生效。"
        print(f"已从模板 {args.template} 添加插件：{path}\n{next_step}")
        return 0
    command = args.editor[1:] if args.editor[:1] == ["--"] else args.editor
    if not command:
        raise DevflowError("请用 edit -- <命令> 指定编辑命令。")
    if not repo.workflow_dir.is_dir():
        raise DevflowError("没有流程工作副本。先运行 init 或 load。")
    if code := subprocess.run(command, cwd=repo.workflow_dir, check=False).returncode:
        raise DevflowError(f"编辑命令退出码为 {code}，未发布。请检查工作副本。")
    return cmd_save(repo, args)


def main(argv: list[str]) -> int:
    if sys.version_info < MIN_PYTHON:
        print(f"devflow：需要 Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} 及以上版本，当前是 {sys.version.split()[0]}。", file=sys.stderr)
        return 1
    parser = argparse.ArgumentParser(prog="devflow", description="管理当前 git 仓库的私有开发流程。")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init").add_argument("--identity", type=Path, default=Path.home() / ".config/devflow/age-identity.txt")
    for name in ("status", "save", "guard"):
        sub.add_parser(name)
    sub.add_parser("edit").add_argument("editor", nargs=argparse.REMAINDER, metavar="命令")
    add_p = sub.add_parser("add-plugin")
    target_group = add_p.add_mutually_exclusive_group(required=True)
    target_group.add_argument("--stage")
    target_group.add_argument("--shared", action="store_true")
    add_p.add_argument("--template", required=True)
    add_s = sub.add_parser("add-stage")
    add_s.add_argument("--id", required=True)
    add_s.add_argument("--title", required=True)
    add_s.add_argument("--summary", default="")
    pos_group = add_s.add_mutually_exclusive_group()
    pos_group.add_argument("--before")
    pos_group.add_argument("--after")
    add_s.add_argument("--confirm", action="store_true")
    add_s.add_argument("--disabled", action="store_true")
    add_s.add_argument("--on-failure", default=None)
    add_s.add_argument("--route", action="append", default=[])
    diff_p = sub.add_parser("diff")
    diff_p.add_argument("--from", dest="from_ref", default=BRANCH_NAME)
    diff_p.add_argument("--to", dest="to_ref", default="working")
    diff_p.add_argument("--prefix", default="")
    diff_p.add_argument("--output", type=Path, default=None)
    load_p = sub.add_parser("load")
    load_p.add_argument("--rev", default=BRANCH_NAME)
    load_p.add_argument("--force", action="store_true")
    sub.add_parser("serve").add_argument("--port", type=int, default=0)
    gate_p = sub.add_parser("gate")
    gate_p.add_argument("--stage", required=True)
    ev_group = gate_p.add_mutually_exclusive_group(required=True)
    ev_group.add_argument("--evidence")
    ev_group.add_argument("--evidence-file")
    gate_p.add_argument("--fingerprint", required=True)
    gate_p.add_argument("--json", action="store_true")
    sync_p = sub.add_parser("sync")
    sync_p.add_argument("--file", type=Path, default=None)
    sync_p.add_argument("--exclude", action="store_true")
    args = parser.parse_args(argv)
    try:
        repo = find_repo(Path.cwd())
        if args.command == "serve" or (args.command in ("status", "gate", "diff") and not repo.data_dir.exists()):
            return _dispatch(repo, args)
        with repo.edit():
            return _dispatch(repo, args)
    except (DevflowError, OSError, UnicodeError) as error:
        if args.command == "gate":
            return _gate_out(args, "config-error", "", [str(error)])
        print(f"devflow：{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    if sys.platform != "win32":
        sys.stdout.reconfigure(errors="surrogateescape")
    sys.exit(main(sys.argv[1:]))
