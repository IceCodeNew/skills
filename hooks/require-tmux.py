"""Keep development servers inside tmux sessions."""

import os
from pathlib import Path

from _hook_common import (
    NPM_BOOL_VALUES,
    PKG_BOOL_FLAGS_BY_RUNNER,
    PKG_EXEC_SUBCOMMANDS,
    PKG_RUN_SUBCOMMANDS,
    PKG_VALUE_FLAGS_BY_RUNNER,
    commands,
    deny,
    is_pkg_bool_flag,
    pkg_exec_option_flags,
    run,
    shell_texts,
)

DEV_ACTIONS = {"dev", "start", "serve"}
NPM_RESTART_ACTIONS = {"restart", "res", "rest", "resta", "restar"}
NPX_SERVERS = {"vite", "serve", "http-server", "next", "nuxt", "astro"}
HELP_FLAGS = {"--help", "--version"}
VITE_VALUE_FLAGS = {"-c", "--config", "--base", "-l", "--logLevel", "-m", "--mode", "--host", "--port", "--outDir"}


def _skip_flags(args, value_flags):
    index = 0
    while index < len(args) and args[index].startswith("-"):
        flag = args[index]
        if flag == "--":
            return args[index + 1 :]
        index += 2 if flag in value_flags else 1
    return args[index:]


def _is_npx_dev_server(args, runner="npx", sub=None):
    value_flags, bool_flags = pkg_exec_option_flags(runner, sub)
    index = 0
    while index < len(args) and args[index].startswith("-"):
        flag = args[index]
        if flag == "--":
            index += 1
            break
        if flag in value_flags:
            index += 2
            continue
        if is_pkg_bool_flag(runner, flag, bool_flags) or "=" in flag:
            index += 1
            if runner in {"npm", "npx"} and is_pkg_bool_flag(runner, flag, bool_flags) and index < len(args) and args[index] in NPM_BOOL_VALUES:
                index += 1
            continue
        # Unknown leading flag (e.g. `--some-opt /tmp/c`): fall back to checking any remaining server name.
        return any(Path(tok).name in NPX_SERVERS for tok in args[index + 1 :]) and not any(tok in HELP_FLAGS for tok in args)
    rest = args[index:]
    if not rest:
        return False
    target, target_args = Path(rest[0]).name, rest[1:]
    if target not in NPX_SERVERS or any(arg in HELP_FLAGS for arg in target_args):
        return False
    if target in {"serve", "http-server"}:
        return True
    return _is_dev_server([target, *target_args])


def _is_pkg_run_dev_server(exe, args):
    value_flags = PKG_VALUE_FLAGS_BY_RUNNER.get(exe, set())
    bool_flags = PKG_BOOL_FLAGS_BY_RUNNER.get(exe, set())
    index = 0
    while index < len(args) and args[index].startswith("-"):
        flag = args[index]
        if flag == "--":
            index += 1
            break
        if flag in value_flags:
            index += 2
            continue
        if is_pkg_bool_flag(exe, flag, bool_flags) or "=" in flag:
            index += 1
            if exe == "npm" and is_pkg_bool_flag(exe, flag, bool_flags) and index < len(args) and args[index] in NPM_BOOL_VALUES:
                index += 1
            continue
        # Unknown option inside `npm run` (e.g. `--unknown /tmp/c dev`): inspect subsequent non-flag args.
        tail = [tok for tok in args[index + 1 :] if not tok.startswith("-")]
        return any(tok in DEV_ACTIONS for tok in tail)
    return bool(index < len(args) and args[index] in DEV_ACTIONS)


def _is_pkg_dev_server(exe, args):
    value_flags = PKG_VALUE_FLAGS_BY_RUNNER.get(exe, set())
    bool_flags = PKG_BOOL_FLAGS_BY_RUNNER.get(exe, set())
    top_actions = DEV_ACTIONS | (NPM_RESTART_ACTIONS if exe == "npm" else set())
    index = 0
    while index < len(args) and args[index].startswith("-"):
        flag = args[index]
        if flag == "--":
            index += 1
            break
        if flag in value_flags:
            index += 2
            continue
        if is_pkg_bool_flag(exe, flag, bool_flags) or "=" in flag:
            index += 1
            if exe == "npm" and is_pkg_bool_flag(exe, flag, bool_flags) and index < len(args) and args[index] in NPM_BOOL_VALUES:
                index += 1
            continue
        # Unknown leading flag: check any exec/run subcommand or top-level dev action in the remaining args.
        tail = args[index + 1 :]
        for pos, tok in enumerate(tail):
            if tok in PKG_EXEC_SUBCOMMANDS and _is_npx_dev_server(tail[pos + 1 :], exe, tok):
                return True
            if tok in PKG_RUN_SUBCOMMANDS and _is_pkg_run_dev_server(exe, tail[pos + 1 :]):
                return True
        return any(tok in top_actions for tok in tail if not tok.startswith("-"))
    rest = args[index:]
    if not rest:
        return False
    if rest[0] in top_actions:
        return True
    if rest[0] in PKG_RUN_SUBCOMMANDS:
        return _is_pkg_run_dev_server(exe, rest[1:])
    if rest[0] in PKG_EXEC_SUBCOMMANDS:
        return _is_npx_dev_server(rest[1:], exe, rest[0])
    return False


def _is_dev_server(words):
    exe, args = Path(words[0]).name, words[1:]
    if exe in {"npm", "pnpm", "bun", "yarn"}:
        return _is_pkg_dev_server(exe, args)
    if exe == "vite":
        if any(arg in HELP_FLAGS for arg in args):
            return False
        sub = _skip_flags(args, VITE_VALUE_FLAGS)
        return not sub or sub[0] not in {"build", "optimize"}
    if exe == "uvicorn":
        return not any(arg in HELP_FLAGS for arg in args)
    if exe in {"npx", "bunx"}:
        return _is_npx_dev_server(args, exe)
    if exe == "next":
        if any(arg in HELP_FLAGS for arg in args):
            return False
        sub = _skip_flags(args, set())
        return not sub or sub[0] in {"dev", "start"}
    if exe in {"nuxt", "astro"}:
        return _skip_flags(args, set())[:1] in (["dev"], ["start"], ["preview"])
    if exe == "fastapi":
        return _skip_flags(args, set())[:1] in (["dev"], ["run"])
    return False


def check(payload):
    if os.environ.get("TMUX"):
        return {}
    for text in shell_texts(payload):
        if any(_is_dev_server(words) for words in commands(text)):
            return deny("dev server 必须在 tmux 中运行；使用 tmux new-session -d -s dev '<command>'，并继续其他任务。")
    return {}


if __name__ == "__main__":
    run(check)
