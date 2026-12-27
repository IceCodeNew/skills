"""Report bounded, file-local diagnostics after edits."""

import os
import shutil
import subprocess
from pathlib import Path

from _hook_common import run

MAX_DIAGNOSTIC_CHARS = 8000
LINTERS = {
    ".py": ["ruff", "check"],
    ".ts": ["oxlint"],
    ".tsx": ["oxlint"],
    ".js": ["oxlint"],
    ".jsx": ["oxlint"],
    ".rs": ["rustfmt", "--check"],
    ".go": ["gofmt", "-d"],
}


def post_edit(payload):
    tool_input = payload.get("tool_input") or {}
    raw_path = tool_input.get("file_path") or ""
    if not raw_path:
        return {}
    file = Path(raw_path)
    if not file.is_absolute():
        file = Path(payload["cwd"]) / file
    file = file.resolve()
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
            body = f"{res.stdout}{res.stderr}"
            if len(body) > MAX_DIAGNOSTIC_CHARS:
                body = body[:MAX_DIAGNOSTIC_CHARS] + "\n...(truncated)"
            msg = f"Post-edit {cmd[0]} exit {res.returncode}:\n{body}"
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": msg}}


if __name__ == "__main__":
    run(post_edit)
