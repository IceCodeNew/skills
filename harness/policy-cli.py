"""Evaluate user_prompt, pre_tool and post_edit events from trusted harness adapters."""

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

_CHECK_ERRORS = (PolicyError, OSError, ValueError, KeyError, TypeError, HTTPException, subprocess.SubprocessError)


def _text(value, field):
    if not isinstance(value, str) or not value:
        raise PolicyError(f"{field} must be a non-empty string")
    return value


def evaluate(event, *, host):
    if not isinstance(event, dict) or not isinstance(event.get("input"), dict):
        raise PolicyError("Expected a JSON event with an input object")
    cwd = event.get("cwd")
    if not isinstance(cwd, os.PathLike):
        cwd = Path(_text(cwd, "cwd"))
    args = event["input"]
    session = {"push_host": host, "session_id": event.get("session_id")}
    if event.get("event") == "user_prompt":
        if event.keys() != {"event", "source", "session_id", "cwd", "input"} or event["source"] != "user" or args.keys() != {"text"}:
            raise PolicyError("Expected a single user text message with a host session")
        import_module("protected-branches").record_push(
            {**session, "prompt": _text(args["text"], "input.text")}, get_cwd=lambda: cwd,
        )
        return {"decision": "allow"}
    tool = _text(event.get("tool"), "tool")
    payload = {"tool_name": tool, "tool_input": args, "cwd": cwd, **session}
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
        if not any(branches.merge_target(words, cwd, merge_hint="如需合并，请用户自行合并。") for _, entries in parsed for words in entries):
            return {"decision": "allow"}
    return {"decision": "deny", "reason": "此处不能合并 PR，请用户自行合并。"}


def _eval_host(kind, tool, args, cwd, *, host, session_id):
    event = {"event": kind, "tool": tool, "input": args, "cwd": cwd, "session_id": session_id}
    res = evaluate(event, host=host)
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
    thread = ctx.get("threadId")
    if not thread:
        cwd = Path(_text(ctx.get("cwd"), "context.cwd"))
        if not cwd.is_absolute():
            raise PolicyError("Alma did not provide an absolute working directory")
        return cwd
    # The single-thread endpoint also returns the full conversation.
    current = next((item for item in _alma_api("threads") if item["id"] == thread), None)
    if current is None:
        current = _alma_api("threads/" + quote(thread, safe=""))
    if not isinstance(current, dict) or current.get("id") != thread or not current.get("workspaceId"):
        raise PolicyError("Alma could not resolve the current thread's workspace")
    workspace_id = current["workspaceId"]
    workspace = _alma_api("workspaces/" + quote(workspace_id, safe=""))
    cwd = Path(_text(workspace["path"], "workspace.path"))
    if workspace.get("id", workspace_id) != workspace_id or not cwd.is_absolute() or not cwd.is_dir():
        raise PolicyError("Alma returned an invalid workspace")
    return cwd


class _AlmaCwd:
    """Resolve once when a Git or gh check actually uses the path, never for local guards."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.path = None

    def __fspath__(self):
        if self.path is None:
            self.path = os.fspath(_resolve_alma_cwd(self.ctx))
        return self.path


def _record_alma_push(event):
    call = event["input"]
    # Trust only Alma's single user text, not attachments, agent messages or tool arguments.
    if event.keys() - {"hook", "input", "matcher"} or not isinstance(call, dict):
        return {}
    if call.keys() - {"threadId", "content", "parts", "model", "providerId", "source", "origin"}:
        return {}
    session_id = call.get("threadId")
    prompt = call.get("content")
    if not isinstance(session_id, str) or not session_id.strip() or not isinstance(prompt, str):
        return {}
    if call.get("parts") != [{"type": "text", "text": prompt}]:
        return {}
    if call.get("source") not in (None, "user") or call.get("origin") not in (None, {"kind": "human"}):
        return {}
    return import_module("protected-branches").record_push(
        {"push_host": "alma", "session_id": session_id, "prompt": prompt}, get_cwd=lambda: _resolve_alma_cwd(call),
    )


_ALMA_CLEANUP = (
    "For authorized cleanup, use `trash-put -- <paths>` (or `trash <paths>` if unavailable) and verify the result. "
    "Hooks block `rm`, not cleanup. If a hook cancels your `rm`, do this yourself only for the original targets "
    "still authorized. Omit flags like `-rf`. Never bypass conditions or run other parts of the canceled command. "
    "This does not apply to other cancellations."
)


def _alma_post_edit(call):
    res = call.get("result")
    args = call.get("args")
    if call.get("tool") not in ("Edit", "Write") or not isinstance(res, (str, dict)) or not isinstance(args, dict):
        return {}
    try:
        path = Path(_text(args.get("path") or args.get("file_path"), "input.path"))
        # Only legacy edits without a host context are relative to the hook process.
        ctx = call.get("context") or {"cwd": os.getcwd()}
        cwd = path.parent if path.is_absolute() else _resolve_alma_cwd(ctx)
        msg = _eval_host("post_edit", call["tool"], args, cwd, host="alma", session_id=None)
    except _CHECK_ERRORS:
        msg = "Post-edit check unavailable. Run the project check in the workspace."
    if not msg:
        return {}
    if isinstance(res, str):
        return {"updatedInput": {"result": f"{res}\n{msg}"}}
    prior = res.get("postEditDiagnostic", "")
    if not isinstance(prior, str):
        return {}
    return {"updatedInput": {"result": {**res, "postEditDiagnostic": f"{prior}\n{msg}" if prior else msg}}}


def _handle_alma(event):
    if event["hook"] == "chat.system.transform":
        call = event.get("input")
        prompt = call.get("systemPrompt") if isinstance(call, dict) else None
        if not isinstance(prompt, str) or not prompt.strip() or _ALMA_CLEANUP in prompt:
            return {}
        return {"updatedInput": {"systemPrompt": prompt + "\n\n" + _ALMA_CLEANUP}}
    if event["hook"] == "chat.message.willSend":
        return _record_alma_push(event)
    call = event["input"]
    if event["hook"] == "tool.didExecute":
        return _alma_post_edit(call)
    if event["hook"] != "tool.willExecute":
        raise PolicyError("Unexpected Alma hook")
    ctx = call.get("context") or {}
    _eval_host("pre_tool", call["tool"], call["args"], _AlmaCwd(ctx), host="alma", session_id=ctx.get("threadId"))
    return {"decision": "allow"}


def _handle_dsh(event):
    if event["hook_event_name"] == "UserPromptSubmit":
        return import_module("protected-branches").record_push(
            {**event, "push_host": "dsh"}, get_cwd=lambda: event["cwd"],
        )
    tool, args, cwd = event["tool_name"], event["tool_input"], Path(event["cwd"])
    if event["hook_event_name"] == "PreToolUse":
        target_cwd = cwd / (args.get("workdir") or ".") if tool == "bash" else cwd
        _eval_host("pre_tool", tool, args, target_cwd, host="dsh", session_id=event.get("session_id"))
        return {}
    from time import monotonic

    # dsh allows 35 seconds for the whole hook, including startup and the JSON response.
    deadline = monotonic() + 30
    if tool == "apply_patch":
        paths = re.findall(r"^\*\*\* (?:Add File|Update File|Move to): (.+)$", args["input"], re.MULTILINE)
    else:
        paths = [args["file_path"]]
    check_file = import_module("post-edit-check").check_file
    msgs = []
    for path in dict.fromkeys(paths):
        if msg := check_file(cwd, _text(path, "input.path"), deadline=deadline):
            msgs.append(msg)
        if monotonic() >= deadline:
            msgs.append("Post-edit time limit reached. Run the project check explicitly.")
            break
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "\n".join(msgs)}} if msgs else {}


if __name__ == "__main__":
    host = sys.argv[2] if len(sys.argv) == 3 and sys.argv[1] == "--host" else None
    try:
        data = json.load(sys.stdin)
        if host in (None, "pi"):
            output = evaluate(data, host=host or "portable")
        else:
            output = {"alma": _handle_alma, "dsh": _handle_dsh}[host](data)
    except _CHECK_ERRORS as error:
        if host == "dsh":
            print(error, file=sys.stderr)
            sys.exit(2)
        output = {"decision": "block" if host == "alma" else "deny", "reason": str(error)}
    if host == "alma" and "updatedInput" in output:
        # Alma decodes each stdout chunk separately and caps output at 1 MiB.
        line = json.dumps(output, ensure_ascii=True)
        print(line if len(line) < 1024 * 1024 else "{}")
    else:
        print(json.dumps(output, ensure_ascii=False))
