"""Evaluate portable safety events without emitting a harness-specific protocol."""

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

from _hook_common import (
    PolicyError,
    gh_api_method,
    gh_graphql_high_risk,
    gh_pr_subcommand,
    opaque_request_args,
    shell_expansion,
)

ROOT = Path(__file__).resolve().parent


def load_policy(name):
    path = ROOT / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"portable_{name}", path)
    if spec is None or spec.loader is None:
        raise PolicyError(f"Cannot load policy: {name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TOOL_NAMES = {
    "bash": "Bash",
    "write": "Write",
    "edit": "Edit",
}


def require_object(value, name):
    if not isinstance(value, dict):
        raise PolicyError(f"{name} must be an object")
    return value


def require_text(value, name):
    if not isinstance(value, str) or not value:
        raise PolicyError(f"{name} must be a non-empty string")
    return value


def claude_payload(event, *, hook_event, tool_name, tool_input):
    cwd = require_text(event.get("cwd"), "cwd")
    return {
        "hook_event_name": hook_event,
        "tool_name": tool_name,
        "tool_input": require_object(tool_input, "input"),
        "cwd": cwd,
    }


def normalize_pre_tool(event):
    tool = require_text(event.get("tool"), "tool").lower()
    tool_name = TOOL_NAMES.get(tool)
    if tool_name is None:
        raise PolicyError(f"Unsupported pre_tool tool: {tool}")
    tool_input = require_object(event.get("input"), "input")
    if tool == "bash":
        require_text(tool_input.get("command"), "input.command")
    return claude_payload(
        event,
        hook_event="PreToolUse",
        tool_name=tool_name,
        tool_input=tool_input,
    )


def normalize_post_edit(event):
    tool = require_text(event.get("tool"), "tool").lower()
    if tool not in {"edit", "write"}:
        raise PolicyError(f"Unsupported post_edit tool: {tool}")
    tool_input = require_object(event.get("input"), "input")
    file_path = tool_input.get("path", tool_input.get("file_path"))
    require_text(file_path, "input.path")
    return claude_payload(
        event,
        hook_event="PostToolUse",
        tool_name=TOOL_NAMES[tool],
        tool_input={**tool_input, "file_path": file_path},
    )


def from_claude_result(result):
    if result is None:
        output = {}
    elif isinstance(result, dict):
        output = result
    else:
        return {
            "decision": "deny",
            "reason": "Safety policy returned a non-object result",
        }
    specific = output.get("hookSpecificOutput") or {}
    if not isinstance(specific, dict):
        return {
            "decision": "deny",
            "reason": "Safety policy returned an invalid hook result",
        }
    if specific.get("permissionDecision") == "deny":
        return {
            "decision": "deny",
            "reason": specific.get(
                "permissionDecisionReason", "Safety policy denied the operation"
            ),
        }
    context = specific.get("additionalContext")
    if isinstance(context, str) and context:
        return {"decision": "diagnostic", "message": context}
    if output:
        return {
            "decision": "deny",
            "reason": "Safety policy returned an unsupported result",
        }
    return {"decision": "allow"}


def merge_request(words, text=""):
    executable = Path(words[0]).name
    if executable not in {"gh", "curl", "wget"}:
        return False
    args = words[1:]
    if shell_expansion(text) or opaque_request_args(executable, args):
        raise PolicyError(
            f"无法静态确认高风险 GitHub 操作：请为 {executable} 提供明确的子命令、URL 和请求内容。"
        )
    joined = " ".join(words)
    if executable == "gh":
        subcommand = gh_pr_subcommand(words)
        if subcommand is not None and subcommand[0] == "merge":
            return True
        if args[:1] != ["api"]:
            return False
        endpoint = next(
            (
                value
                for value in args[1:]
                if value == "graphql"
                or value.startswith(("repos/", "/repos/", "http://", "https://"))
            ),
            "",
        )
        if endpoint == "graphql":
            return gh_graphql_high_risk(args)
        if re.search(r"/pulls/\d+/merge(?:[/?#]|$)", endpoint):
            return gh_api_method(args) not in {"GET", "HEAD"}
        return False
    if executable in {"curl", "wget"}:
        return bool(
            re.search(r"/pulls/\d+/merge(?:[/?#]|$)", joined)
            or any(
                marker in joined
                for marker in (
                    "mergePullRequest",
                    "enablePullRequestAutoMerge",
                    "enqueuePullRequest",
                )
            )
        )
    return False


def merge_requested(payload, parsed):
    if payload.get("tool_name", "").endswith("__merge_pull_request"):
        return True
    return any(merge_request(words, text) for text, entries in parsed for words in entries)


def deny_merge():
    return {
        "decision": "deny",
        "reason": "通用入口不承载 Claude 合并授权；PR 合并、GitHub merge mutation 和 merge 请求必须在 Claude adapter 中显式授权。",
    }


def evaluate(event):
    if not isinstance(event, dict):
        raise PolicyError("event must be an object")
    kind = require_text(event.get("event"), "event")
    if kind == "pre_tool":
        payload = normalize_pre_tool(event)
        block_rm = load_policy("block-rm")
        require_tmux = load_policy("require-tmux")
        protected_branches = load_policy("protected-branches")
        parsed = protected_branches.check_generic(payload)
        for policy in (block_rm, require_tmux):
            result = policy.check(payload)
            portable = from_claude_result(result)
            if portable["decision"] == "deny":
                return portable
        if merge_requested(payload, parsed):
            return deny_merge()
        return {"decision": "allow"}
    if kind == "post_edit":
        post_edit = load_policy("post-edit-check")
        return from_claude_result(post_edit.post_edit(normalize_post_edit(event)))
    raise PolicyError(f"Unsupported event: {kind}")


def main():
    try:
        event = json.load(sys.stdin)
        result = evaluate(event)
    except (
        PolicyError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        ImportError,
        subprocess.SubprocessError,
    ) as error:
        result = {
            "decision": "deny",
            "reason": f"Portable policy could not safely evaluate the event: {error}",
        }
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
