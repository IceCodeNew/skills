"""Keep development servers inside tmux sessions."""

import os
from pathlib import Path

from _hook_common import (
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
VITE_NON_SERVER = {"build", "optimize", *HELP_FLAGS}


def _skip_flags(args, value_flags):
    index = 0
    while index < len(args) and args[index].startswith("-"):
        flag = args[index]
        if flag == "--":
            return args[index + 1 :]
        index += 2 if flag in value_flags else 1
    return args[index:]


def _is_dev_server(words):
    exe, args = Path(words[0]).name, words[1:]
    if exe in {"npm", "pnpm", "bun", "yarn"}:
        rest = _skip_flags(args, PKG_VALUE_FLAGS)
        if not rest:
            return False
        if rest[0] in DEV_ACTIONS:
            return True
        if rest[0] == "run":
            script = _skip_flags(rest[1:], set())
            return bool(script and script[0] in DEV_ACTIONS)
        return False
    if exe == "vite":
        return not any(arg in VITE_NON_SERVER for arg in args)
    if exe == "uvicorn":
        return not any(arg in HELP_FLAGS for arg in args)
    if exe in {"npx", "bunx"}:
        rest = _skip_flags(args, NPX_VALUE_FLAGS)
        return bool(rest and Path(rest[0]).name in NPX_SERVERS and not any(arg in {"build", *HELP_FLAGS} for arg in rest[1:]))
    if exe in {"next", "nuxt", "astro", "fastapi"}:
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
