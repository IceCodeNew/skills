"""Evaluate pre_tool and post_edit JSON events directly or for Alma/dsh hooks."""

import json
import os
import re
import subprocess
import sys
from http.client import HTTPConnection, HTTPException
from importlib import import_module
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hooks"))

from _hook_common import PolicyError


def _text(value, field):
    if not isinstance(value, str) or not value:
        raise PolicyError(f"{field} must be a non-empty string")
    return value


def evaluate(event):
    if not isinstance(event, dict) or not isinstance(event.get("input"), dict):
        raise PolicyError("Expected a JSON event with an input object")
    tool = _text(event.get("tool"), "tool")
    cwd = Path(_text(event.get("cwd"), "cwd"))
    args = event["input"]
    payload = {"tool_name": tool, "tool_input": args, "cwd": str(cwd)}
    if event.get("event") == "post_edit" and tool.lower() in {"edit", "write"}:
        raw_path = args.get("path") or args.get("file_path")
        payload["tool_input"] = {"file_path": str(cwd / _text(raw_path, "input.path"))}
        res = import_module("post-edit-check").post_edit(payload)
        return {"decision": "diagnostic", "message": res["hookSpecificOutput"]["additionalContext"]} if res else {"decision": "allow"}
    if event.get("event") != "pre_tool":
        raise PolicyError("Expected pre_tool or post_edit for an edit or write")
    if tool.lower() == "bash":
        _text(args.get("command"), "input.command")
        payload["tool_name"] = "Bash"
    if not tool.endswith("__merge_pull_request"):
        for name in ("block-rm", "require-tmux"):
            if res := import_module(name).check(payload):
                return {"decision": "deny", "reason": res["hookSpecificOutput"]["permissionDecisionReason"]}
        branches = import_module("protected-branches")
        parsed = branches.check_pushes(payload)
        if not any(branches.merge_target(words, cwd) for _, entries in parsed for words in entries):
            return {"decision": "allow"}
    return {"decision": "deny", "reason": "此处不能合并 PR，请用户自行合并。"}


def _eval_host(kind, tool, args, cwd):
    res = evaluate({"event": kind, "tool": tool, "input": args, "cwd": str(cwd)})
    if res["decision"] == "deny":
        raise ValueError(res["reason"])
    if res["decision"] == "diagnostic" and kind == "post_edit":
        return res["message"]
    if res["decision"] != "allow":
        raise ValueError("Unexpected safety policy response")
    return None


def _alma_api(path):
    port = int(os.getenv("ALMA_PORT") or "23001")
    conn = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        conn.request("GET", "/api/" + path)
        resp = conn.getresponse()
        if resp.status != 200:
            raise ValueError("Alma could not resolve the current workspace")
        return json.load(resp)
    finally:
        conn.close()


def _resolve_alma_cwd(ctx):
    fallback = ctx.get("cwd") or Path.cwd()
    thread = ctx.get("threadId")
    if not thread:
        return fallback
    # The single-thread endpoint also returns the full conversation.
    current = next((item for item in _alma_api("threads") if item["id"] == thread), None)
    if current is None:
        current = _alma_api("threads/" + quote(thread, safe=""))
    workspace_id = current.get("workspaceId")
    if not workspace_id:
        return fallback
    return _alma_api("workspaces/" + quote(workspace_id, safe=""))["path"]


def _handle_alma(event):
    call = event["input"]
    tool, args = call["tool"], call["args"]
    cwd = _resolve_alma_cwd(call.get("context") or {})
    if event["hook"] == "tool.willExecute":
        _eval_host("pre_tool", tool, args, cwd)
        return {"decision": "allow"}
    if not (msg := _eval_host("post_edit", tool, args, cwd)):
        return {}
    res = call["result"]
    if isinstance(res, dict):
        return {"updatedInput": {"result": {**res, "postEditDiagnostic": msg}}}
    return {"updatedInput": {"result": f"{res}\n{msg}"}} if isinstance(res, str) else {}


def _handle_dsh(event):
    tool, args, cwd = event["tool_name"], event["tool_input"], Path(event["cwd"])
    if event["hook_event_name"] == "PreToolUse":
        target_cwd = cwd / (args.get("workdir") or ".") if tool == "bash" else cwd
        _eval_host("pre_tool", tool, args, target_cwd)
        return {}
    if tool == "apply_patch":
        paths = re.findall(r"^\*\*\* (?:Add File|Update File|Move to): (.+)$", args["input"], re.MULTILINE)
    else:
        paths = [args["file_path"]]
    msgs = [msg for path in dict.fromkeys(paths) if (msg := _eval_host("post_edit", "edit", {"path": path}, cwd))]
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "\n".join(msgs)}} if msgs else {}


if __name__ == "__main__":
    host = sys.argv[2] if len(sys.argv) == 3 and sys.argv[1] == "--host" else None
    try:
        data = json.load(sys.stdin)
        output = {"alma": _handle_alma, "dsh": _handle_dsh}[host](data) if host else evaluate(data)
    except (PolicyError, OSError, ValueError, KeyError, TypeError, HTTPException, subprocess.SubprocessError) as error:
        if host == "dsh":
            print(error, file=sys.stderr)
            sys.exit(2)
        output = {"decision": "block" if host == "alma" else "deny", "reason": str(error)}
    print(json.dumps(output, ensure_ascii=False))
