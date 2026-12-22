import re
from pathlib import Path


def handle(event, evaluate):
    tool, args = event["tool_name"], event["tool_input"]
    cwd = Path(event["cwd"])
    if event["hook_event_name"] == "PreToolUse":
        if tool == "bash":
            cwd /= args.get("workdir", ".")
        evaluate("pre_tool", tool, args, cwd)
        return {}
    if tool == "apply_patch":
        paths = re.findall(
            r"^\*\*\* (?:Add File|Update File|Move to): (.+)$",
            args["input"],
            re.MULTILINE,
        )
    else:
        paths = [args["file_path"]]
    messages = []
    for path in dict.fromkeys(paths):
        message = evaluate("post_edit", "edit", {"path": path}, cwd)
        if message:
            messages.append(message)
    if not messages:
        return {}
    return {
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": "\n".join(messages),
        }
    }
