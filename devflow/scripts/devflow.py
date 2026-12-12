#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from pathlib import Path

MIN_PYTHON = (3, 10)
if sys.version_info >= MIN_PYTHON:
    from devflowlib import guard, ops, pointer, server, templates, workflow
    from devflowlib.gitrepo import BRANCH_NAME, DevflowError, Repo, find_repo


def cmd_init(repo: Repo, args: argparse.Namespace) -> int:
    result = ops.init(repo, args.identity)
    print(f"已用完整模板初始化流程，并加密保存到本地分支 {BRANCH_NAME}。")
    print(f"工作副本：{repo.workflow_dir}")
    print(f"入口文件：{repo.entry_file}")
    origin = "新建" if result.created_identity else "沿用已有的文件"
    print(f"身份文件：{result.identity}（{origin}）。备份这个文件，不要放进任何仓库；丢失后，流程分支上的历史版本无法解密。")
    if result.guard.installed:
        print(f"推送保护：已安装（{result.guard.hook}）")
        return 0
    print(f"推送保护：未安装。{result.guard.reason}")
    print("流程已加密保存，但在安装推送保护之前，推送流程分支不会被拒绝。")
    return 1


def cmd_add_plugin(repo: Repo, args: argparse.Namespace) -> int:
    name = templates.add_plugin_from_template(repo.workflow_dir, args.stage, args.template)
    path = workflow.plugin_dir(repo.workflow_dir, args.stage) / name
    print(f"已从模板 {args.template} 添加插件：{path}")
    count = workflow.placeholders(path)
    if count:
        print(f"插件中有 {count} 处待填写的内容（{{{{…}}}}）。填完后运行 save。")
    else:
        print("运行 save 使插件生效。")
    return 0


def cmd_status(repo: Repo, args: argparse.Namespace) -> int:
    print("\n".join(ops.status(repo)))
    return 0


def cmd_save(repo: Repo, args: argparse.Namespace) -> int:
    result = ops.save(repo)
    if result.status == ops.SaveStatus.INVALID:
        print("未保存。先修正以下问题：")
        print("\n".join(f"- {problem}" for problem in result.problems))
        return 1
    if result.status == ops.SaveStatus.UNCHANGED:
        print(f"内容没有变化，已重新生成入口文件 {repo.entry_file}。")
    else:
        print(f"已加密保存新版本到 {BRANCH_NAME}，并更新入口文件 {repo.entry_file}。")
    return 0


def cmd_load(repo: Repo, args: argparse.Namespace) -> int:
    result = ops.load(repo, args.rev, args.force)
    print(f"已把版本 {args.rev} 恢复到工作副本 {repo.workflow_dir}。")
    if result.status == ops.SaveStatus.INVALID:
        print("该版本未通过校验，入口文件没有更新：")
        print("\n".join(f"- {problem}" for problem in result.problems))
        return 1
    if result.status == ops.SaveStatus.SAVED:
        print(f"恢复的内容已作为新版本保存到 {BRANCH_NAME}。")
    return 0


def cmd_guard(repo: Repo, args: argparse.Namespace) -> int:
    state = guard.install(repo)
    if not state.installed:
        print(f"推送保护：未安装。{state.reason}")
        return 1
    print(f"推送保护：已安装（{state.hook}）")
    return 0


def cmd_serve(repo: Repo, args: argparse.Namespace) -> int:
    server.serve(repo, args.port)
    return 0


def cmd_sync(repo: Repo, args: argparse.Namespace) -> int:
    files = [args.file.expanduser().resolve()] if args.file is not None else pointer.repository_files(repo)
    for path in files:
        outcome = pointer.sync_pointer(path)
        pointer.record(repo, path)
        if outcome == "unchanged":
            print(f"{path} 中已有读取流程的指引，没有修改。")
        else:
            print(f"已在 {path} 中写入读取流程的指引。")
    return 0


def parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="devflow", description="管理当前 git 仓库的私有开发流程。")
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="用完整模板初始化流程，加密保存到本地分支，并安装推送保护")
    init.add_argument(
        "--identity",
        type=Path,
        default=Path.home() / ".config" / "devflow" / "age-identity.txt",
        help="age 身份文件，默认 ~/.config/devflow/age-identity.txt；文件不存在时新建",
    )
    init.set_defaults(run=cmd_init)

    commands.add_parser("status", help="显示流程分支、工作副本、入口文件、指引块、推送保护和待修正的问题").set_defaults(run=cmd_status)
    commands.add_parser("save", help="校验工作副本，更新入口文件，并加密保存新版本").set_defaults(run=cmd_save)
    commands.add_parser("guard", help="安装或更新推送保护钩子").set_defaults(run=cmd_guard)

    add_plugin = commands.add_parser("add-plugin", help="把插件模板复制到某个环节")
    add_plugin.add_argument("--stage", required=True, help="环节 id，例如 testing")
    add_plugin.add_argument("--template", required=True, help="模板，例如 development/remote-build.md")
    add_plugin.set_defaults(run=cmd_add_plugin)

    load = commands.add_parser("load", help="把流程分支上的某个版本恢复到工作副本")
    load.add_argument("--rev", default=BRANCH_NAME, help="要恢复的版本，默认是最新版本")
    load.add_argument("--force", action="store_true", help="丢弃工作副本中未保存的修改")
    load.set_defaults(run=cmd_load)

    serve = commands.add_parser("serve", help="在 127.0.0.1 上启动流程编辑界面")
    serve.add_argument("--port", type=int, default=0, help="监听端口，默认由系统分配空闲端口")
    serve.set_defaults(run=cmd_serve)

    sync = commands.add_parser("sync", help="在 agent 说明文件中写入读取本流程的指引")
    sync.add_argument(
        "--file",
        type=Path,
        default=None,
        help="agent 说明文件；默认是仓库根目录的 AGENTS.md，同时更新已有的 CLAUDE.md 和 .claude/CLAUDE.md",
    )
    sync.set_defaults(run=cmd_sync)
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    if sys.version_info < MIN_PYTHON:
        print(f"devflow：需要 Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} 及以上版本，当前是 {sys.version.split()[0]}。", file=sys.stderr)
        return 1
    args = parse(argv)
    try:
        repo = find_repo(Path.cwd())
        if args.run in (cmd_status, cmd_serve):
            return args.run(repo, args)
        with repo.edit():
            return args.run(repo, args)
    except DevflowError as error:
        print(f"devflow：{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
