"""Evaluate pre_tool and post_edit JSON events without Claude session grants."""

import json
import subprocess
import sys
from importlib import import_module
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hooks"))

from _hook_common import PolicyError


def text(value, field):
    if not isinstance(value, str) or not value:
        raise PolicyError(f"{field} must be a non-empty string")
    return value


def evaluate(event):
    if not isinstance(event, dict) or not isinstance(event.get("input"), dict):
        raise PolicyError("Expected a JSON event with an input object")
    tool = text(event.get("tool"), "tool")
    cwd = Path(text(event.get("cwd"), "cwd"))
    args = event["input"]
    payload = {"tool_name": tool, "tool_input": args, "cwd": str(cwd)}
    if event.get("event") == "post_edit" and tool.lower() in {"edit", "write"}:
        path = text(args.get("path", args.get("file_path")), "input.path")
        payload["tool_input"] = {"file_path": str(cwd / path)}
        result = import_module("post-edit-check").post_edit(payload)
        if result:
            message = result["hookSpecificOutput"]["additionalContext"]
            return {"decision": "diagnostic", "message": message}
        return {"decision": "allow"}
    if event.get("event") != "pre_tool":
        raise PolicyError("Expected pre_tool or post_edit for an edit or write")
    if tool.lower() == "bash":
        text(args.get("command"), "input.command")
        payload["tool_name"] = "Bash"
    if not tool.endswith("__merge_pull_request"):
        for name in ("block-rm", "require-tmux"):
            result = import_module(name).check(payload)
            if result:
                reason = result["hookSpecificOutput"]["permissionDecisionReason"]
                return {"decision": "deny", "reason": reason}
        branches = import_module("protected-branches")
        parsed = branches.check_pushes(payload)
        if not any(
            branches.merge_target(words, cwd)
            for _, entries in parsed
            for words in entries
        ):
            return {"decision": "allow"}
    return {
        "decision": "deny",
        "reason": "通用入口不接受 Claude 合并授权。请用户自行合并 PR。",
    }


if __name__ == "__main__":
    try:
        decision = evaluate(json.load(sys.stdin))
    except (
        PolicyError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
    ) as error:
        decision = {"decision": "deny", "reason": str(error)}
    print(json.dumps(decision, ensure_ascii=False))
