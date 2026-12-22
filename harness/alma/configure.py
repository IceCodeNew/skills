import json

from bridge import MCP, command, replace


def configure(directory, python, uninstall):
    path = directory / "hooks.json"
    data = json.loads(path.read_text()) if path.exists() else {}
    hooks = data.setdefault("hooks", {})
    run = command(python, "alma")
    for event, matcher in [
        ("tool.willExecute", f"^(?:Bash|{MCP})$"),
        ("tool.didExecute", "^(?:Write|Edit)$"),
    ]:
        groups = hooks.get(event, [])
        for group in groups[:]:
            items = group.get("hooks", [])
            remaining = [item for item in items if item.get("command") != run]
            if len(remaining) != len(items):
                if remaining:
                    group["hooks"] = remaining
                else:
                    groups.remove(group)
        if not uninstall:
            item = {"command": run, "timeout": 35000, "enabled": True}
            groups.append({"matcher": matcher, "hooks": [item]})
        if groups:
            hooks[event] = groups
        else:
            hooks.pop(event, None)
    if not hooks:
        data.pop("hooks")
    if data or path.exists():
        replace(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
