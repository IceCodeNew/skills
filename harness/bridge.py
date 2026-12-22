"""Run the portable JSON policy within the host's command timeout."""

import json
import shlex
import shutil
import subprocess
import sys
import tempfile
from http.client import HTTPException
from pathlib import Path

POLICY = Path(__file__).resolve().parents[1] / "hooks/policy-cli.py"
MCP = r".+__(?:merge_pull_request|ctx_(?:execute(?:_file)?|batch(?:_execute)?))"


def command(python, host):
    return shlex.join([str(python), "-E", "-s", str(Path(__file__).resolve()), host])


def replace(path, content):
    if path.exists() and path.read_text() == content:
        return
    # Dotfile managers link these files, so write through the link.
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temp:
        temp.write(content)
    if path.exists():
        shutil.copymode(path, temp.name)
    Path(temp.name).replace(path)


def evaluate(kind, tool, args, cwd):
    event = {"event": kind, "tool": tool, "input": args, "cwd": str(cwd)}
    response = subprocess.run(
        [sys.executable, "-E", "-s", POLICY],
        input=json.dumps(event),
        text=True,
        capture_output=True,
        timeout=25,
        check=True,
    )
    result = json.loads(response.stdout)
    if result["decision"] == "deny":
        raise ValueError(result["reason"])
    if result["decision"] == "diagnostic" and kind == "post_edit":
        return result["message"]
    if result["decision"] != "allow":
        raise ValueError("Unexpected safety policy response")
    return None


if __name__ == "__main__":
    from alma.hook import handle as alma
    from dsh.hook import handle as dsh

    host = sys.argv[1]
    try:
        output = {"alma": alma, "dsh": dsh}[host](json.load(sys.stdin), evaluate)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        HTTPException,
        subprocess.SubprocessError,
    ) as error:
        # Both hosts let a crashed command proceed unless it explicitly blocks.
        if host == "dsh":
            print(error, file=sys.stderr)
            sys.exit(2)
        output = {"decision": "block", "reason": str(error)}
    print(json.dumps(output, ensure_ascii=False))
