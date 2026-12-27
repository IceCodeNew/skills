"""Keep development servers inside tmux sessions."""

import os
from pathlib import Path

from _hook_common import commands, deny, run, shell_texts

DEV, NPX, HELP = {"dev", "start", "serve"}, {"vite", "serve", "http-server", "next", "nuxt", "astro"}, {"--help", "--version"}


def _is_dev_server(ws):
    exe, a = Path(ws[0]).name, ws[1:]
    if exe in {"npm", "pnpm", "bun", "yarn"}:
        return bool(a and (a[0] in DEV or (a[0] == "run" and len(a) > 1 and a[1] in DEV)))
    if exe == "vite":
        return not a or a[0] in {"dev", "serve", "preview"} or a[0].startswith("--host")
    if exe == "uvicorn":
        return not any(x in HELP for x in a)
    if exe in {"npx", "bunx"}:
        return bool(a and Path(a[0]).name in NPX and not any(x in {"build", *HELP} for x in a))
    return exe in {"next", "nuxt", "astro", "fastapi"} and a[:1] in (["dev"], ["run"])


def check(payload):
    return deny("dev server 必须在 tmux 中运行；使用 tmux new-session -d -s dev '<command>'。") if not os.environ.get("TMUX") and any(_is_dev_server(ws) for t in shell_texts(payload) for ws in commands(t)) else {}


if __name__ == "__main__":
    run(check)
