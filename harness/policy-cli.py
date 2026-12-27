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


def _text(val, field):
    if not isinstance(val, str) or not val:
        raise PolicyError(f"{field} must be a non-empty string")
    return val


def evaluate(ev):
    if not isinstance(ev, dict) or not isinstance(ev.get("input"), dict):
        raise PolicyError("Expected a JSON event with an input object")
    tool, cwd, args = _text(ev.get("tool"), "tool"), Path(_text(ev.get("cwd"), "cwd")), ev["input"]
    payload = {"tool_name": tool, "tool_input": args, "cwd": str(cwd)}
    if ev.get("event") == "post_edit" and tool.lower() in {"edit", "write"}:
        payload["tool_input"] = {"file_path": str(cwd / _text(args.get("path", args.get("file_path")), "input.path"))}
        res = import_module("post-edit-check").post_edit(payload)
        return {"decision": "diagnostic", "message": res["hookSpecificOutput"]["additionalContext"]} if res else {"decision": "allow"}
    if ev.get("event") != "pre_tool":
        raise PolicyError("Expected pre_tool or post_edit for an edit or write")
    if tool.lower() == "bash":
        _text(args.get("command"), "input.command")
        payload["tool_name"] = "Bash"
    if not tool.endswith("__merge_pull_request"):
        for name in ("block-rm", "require-tmux"):
            if res := import_module(name).check(payload):
                return {"decision": "deny", "reason": res["hookSpecificOutput"]["permissionDecisionReason"]}
        br = import_module("protected-branches")
        if not any(br.merge_target(w, cwd) for _, entries in br.check_pushes(payload) for w in entries):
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
    conn = HTTPConnection("127.0.0.1", int(os.getenv("ALMA_PORT", "23001")), timeout=2)
    try:
        conn.request("GET", "/api/" + path)
        if (resp := conn.getresponse()).status != 200:
            raise ValueError("Alma could not resolve the current workspace")
        return json.load(resp)
    finally:
        conn.close()


def _alma(ev):
    call = ev["input"]
    tool, args, ctx = call["tool"], call["args"], call.get("context") or {}
    if tid := ctx.get("threadId"):
        cur = next((t for t in _alma_api("threads") if t["id"] == tid), None) or _alma_api("threads/" + quote(tid, safe=""))
        cwd = _alma_api("workspaces/" + quote(cur["workspaceId"], safe=""))["path"]
    else:
        cwd = ctx.get("cwd") or Path.cwd()
    if ev["hook"] == "tool.willExecute":
        _eval_host("pre_tool", tool, args, cwd)
        return {"decision": "allow"}
    if not (msg := _eval_host("post_edit", tool, args, cwd)):
        return {}
    res = call["result"]
    return {"updatedInput": {"result": {**res, "postEditDiagnostic": msg}}} if isinstance(res, dict) else {"updatedInput": {"result": f"{res}\n{msg}"}} if isinstance(res, str) else {}


def _dsh(ev):
    tool, args, cwd = ev["tool_name"], ev["tool_input"], Path(ev["cwd"])
    if ev["hook_event_name"] == "PreToolUse":
        _eval_host("pre_tool", tool, args, cwd / (args.get("workdir") or ".") if tool == "bash" else cwd)
        return {}
    paths = re.findall(r"^\*\*\* (?:Add File|Update File|Move to): (.+)$", args["input"], re.MULTILINE) if tool == "apply_patch" else [args["file_path"]]
    msgs = [m for p in dict.fromkeys(paths) if (m := _eval_host("post_edit", "edit", {"path": p}, cwd))]
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "\n".join(msgs)}} if msgs else {}


if __name__ == "__main__":
    host = sys.argv[2] if len(sys.argv) == 3 and sys.argv[1] == "--host" else None
    try:
        data = json.load(sys.stdin)
        out = {"alma": _alma, "dsh": _dsh}[host](data) if host else evaluate(data)
    except (PolicyError, OSError, ValueError, KeyError, TypeError, HTTPException, subprocess.SubprocessError) as err:
        if host == "dsh":
            print(err, file=sys.stderr)
            sys.exit(2)
        out = {"decision": "block" if host == "alma" else "deny", "reason": str(err)}
    print(json.dumps(out, ensure_ascii=False))
