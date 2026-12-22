"""Reject shell rm execution in every permission mode."""

import shutil
from pathlib import Path

from _hook_common import commands, deny, run, shell_texts


def check(payload):
    for text in shell_texts(payload):
        entries = commands(text)
        if any(Path(words[0]).name == "rm" for words in entries):
            trash = "trash-put --" if shutil.which("trash-put") else "trash"
            return deny(
                f"禁止执行 rm；请改用 {trash} <path>，不要通过包装命令绕过。"
            )
    return {}


if __name__ == "__main__":
    run(check)
