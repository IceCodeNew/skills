"""Keep development servers inside tmux sessions."""

import os
from pathlib import Path

from _hook_common import commands, deny, run, shell_texts

DEV_ACTIONS = {"dev", "start", "serve"}
NPX_SERVERS = {"vite", "serve", "http-server", "next", "nuxt", "astro"}
HELP_FLAGS = {"--help", "--version"}


def _is_dev_server(words):
    exe, args = Path(words[0]).name, words[1:]
    if exe in {"npm", "pnpm", "bun", "yarn"}:
        return bool(args and (args[0] in DEV_ACTIONS or (args[0] == "run" and len(args) > 1 and args[1] in DEV_ACTIONS)))
    if exe == "vite":
        return not args or args[0] in {"dev", "serve", "preview"} or args[0].startswith("--host")
    if exe == "uvicorn":
        return not any(a in HELP_FLAGS for a in args)
    if exe in {"npx", "bunx"}:
        return bool(args and Path(args[0]).name in NPX_SERVERS and not any(a in {"build", *HELP_FLAGS} for a in args))
    return exe in {"next", "nuxt", "astro", "fastapi"} and args[:1] in (["dev"], ["run"])


def check(payload):
    if os.environ.get("TMUX"):
        return {}
    for text in shell_texts(payload):
        if any(_is_dev_server(words) for words in commands(text)):
            return deny("dev server 必须在 tmux 中运行；使用 tmux new-session -d -s dev '<command>'，并继续其他任务。")
    return {}


if __name__ == "__main__":
    run(check)
