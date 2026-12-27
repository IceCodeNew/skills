"""Keep development servers inside tmux sessions."""

import os
from pathlib import Path

from _hook_common import (
    NPX_BOOL_FLAGS,
    NPX_VALUE_FLAGS,
    PKG_VALUE_FLAGS,
    commands,
    deny,
    run,
    shell_texts,
)

DEV_ACTIONS = {"dev", "start", "serve"}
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


def _is_npx_dev_server(args):
    value_flags = {*NPX_VALUE_FLAGS, *PKG_VALUE_FLAGS}
    index = 0
    while index < len(args) and args[index].startswith("-"):
        flag = args[index]
        if flag == "--":
            index += 1
            break
        if flag in value_flags:
            index += 2
            continue
        if flag in NPX_BOOL_FLAGS or "=" in flag:
            index += 1
            continue
        # Unknown leading flag (e.g. `--cache /tmp/c`): fall back to checking any remaining server name.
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


def _is_dev_server(words):
    exe, args = Path(words[0]).name, words[1:]
    if exe in {"npm", "pnpm", "bun", "yarn"}:
        rest = _skip_flags(args, PKG_VALUE_FLAGS)
        if not rest:
            return False
        if rest[0] in DEV_ACTIONS:
            return True
        if rest[0] in {"run", "run-script"}:
            script = _skip_flags(rest[1:], PKG_VALUE_FLAGS)
            return bool(script and script[0] in DEV_ACTIONS)
        if exe == "npm" and rest[0] in {"exec", "x"}:
            return _is_npx_dev_server(rest[1:])
        return False
    if exe == "vite":
        if any(arg in HELP_FLAGS for arg in args):
            return False
        sub = _skip_flags(args, VITE_VALUE_FLAGS)
        return not sub or sub[0] not in {"build", "optimize"}
    if exe == "uvicorn":
        return not any(arg in HELP_FLAGS for arg in args)
    if exe in {"npx", "bunx"}:
        return _is_npx_dev_server(args)
    if exe in {"next", "nuxt", "astro"}:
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
