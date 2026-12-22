"""Report bounded, file-local diagnostics after edits."""

import os
import shutil
import subprocess
from pathlib import Path

from _hook_common import run

LINTERS = {
    ".py": ["ruff", "check"],
    ".ts": ["oxlint"], ".tsx": ["oxlint"], ".js": ["oxlint"], ".jsx": ["oxlint"],
    ".rs": ["rustfmt", "--check"],
    ".go": ["gofmt", "-d"],
}


def post_edit(payload):
    file = Path(payload.get("tool_input", {}).get("file_path", ""))
    prefix = LINTERS.get(file.suffix)
    if not prefix or not file.is_file():
        return {}
    cmd = [*prefix, str(file)]
    if not shutil.which(cmd[0]):
        msg = f"Post-edit check skipped: install {cmd[0]} locally; no package was downloaded."
    else:
        try:
            res = subprocess.run(cmd, cwd=payload["cwd"], env=os.environ, capture_output=True, text=True, timeout=20, check=False)
        except subprocess.TimeoutExpired:
            msg = f"Post-edit {cmd[0]} timed out after 20 seconds. Run the project check explicitly."
        else:
            if res.returncode == 0 and not (cmd[0] == "gofmt" and res.stdout):
                return {}
            msg = f"Post-edit {cmd[0]} exit {res.returncode}:\n{res.stdout}{res.stderr}"
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": msg}}


if __name__ == "__main__":
    run(post_edit)
