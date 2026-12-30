"""Report bounded, file-local diagnostics after edits."""

import shutil
import subprocess
from pathlib import Path
from time import monotonic

from _hook_common import run

MAX_DIAGNOSTIC_CHARS = 8000
LINTER_TIMEOUT = 20
OXLINT = ("oxlint", "--deny-warnings")
LINTERS = {
    ".py": ["ruff", "check"],
    ".ts": OXLINT,
    ".tsx": OXLINT,
    ".js": OXLINT,
    ".jsx": OXLINT,
    ".rs": ["rustfmt", "--check"],
    ".go": ["gofmt", "-d"],
}


def check_file(cwd, raw_path, *, deadline):
    """Return feedback for one file, leaving any batch deadline notice to the caller."""
    try:
        file = (Path(cwd) / raw_path).resolve()
        prefix = LINTERS.get(file.suffix)
        if not prefix or not file.is_file():
            return None
    except (OSError, ValueError):
        return "Post-edit check skipped: could not inspect the file. Check the path and permissions."
    tool = prefix[0]
    if not shutil.which(tool):
        return f"Post-edit check skipped: install {tool} locally; no package was downloaded."
    timeout = LINTER_TIMEOUT if deadline is None else min(LINTER_TIMEOUT, deadline - monotonic())
    if timeout <= 0:
        return None
    try:
        res = subprocess.run([*prefix, str(file)], cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False)
    except OSError:
        return f"Post-edit {tool} could not start. Run the project check explicitly."
    except UnicodeDecodeError:
        return f"Could not decode post-edit {tool} output. Run the project check explicitly."
    except subprocess.TimeoutExpired:
        if timeout < LINTER_TIMEOUT:
            return None  # The caller reports the batch time limit.
        return f"Post-edit {tool} timed out after {LINTER_TIMEOUT} seconds. Run the project check explicitly."
    if res.returncode == 0 and not (tool == "gofmt" and res.stdout):
        return None
    body = f"{res.stdout}{res.stderr}"
    if len(body) > MAX_DIAGNOSTIC_CHARS:
        body = body[:MAX_DIAGNOSTIC_CHARS] + "\n...(truncated)"
    return f"Post-edit {tool} exit {res.returncode}:\n{body}"


def post_edit(payload):
    raw_path = (payload.get("tool_input") or {}).get("file_path")
    if not raw_path or not (msg := check_file(payload["cwd"], raw_path, deadline=None)):
        return {}
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": msg}}


if __name__ == "__main__":
    run(post_edit)
