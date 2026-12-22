"""Register independent hooks and preserve each user's enable/disable choices."""

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROLES = {
    "block-rm": (
        "PreToolUse",
        "Bash|mcp__.*__ctx_(?:execute(?:_file)?|batch(?:_execute)?)",
    ),
    "require-tmux": (
        "PreToolUse",
        "Bash|mcp__.*__ctx_(?:execute(?:_file)?|batch(?:_execute)?)",
    ),
    "protected-branches": (
        "PreToolUse",
        "Bash|mcp__.*__merge_pull_request|mcp__.*__ctx_(?:execute(?:_file)?|batch(?:_execute)?)",
    ),
    "post-edit-check": ("PostToolUse", "Write|Edit"),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--enable", nargs="+", choices=ROLES)
    parser.add_argument("--disable", nargs="+", choices=ROLES)
    parser.add_argument("--uninstall", action="store_true")
    args = parser.parse_args()
    directory = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
    path = directory / "settings.json"
    if args.uninstall and not path.exists():
        return
    directory.mkdir(parents=True, exist_ok=True)
    data = json.loads(path.read_text()) if path.exists() else {}
    original = json.dumps(data, sort_keys=True)
    hooks = data.setdefault("hooks", {})
    env = data.setdefault("env", {})
    root = Path(__file__).resolve().parents[2] / "hooks"
    scripts = {
        str(root / (name + extension)) for name in ROLES for extension in (".py", ".sh")
    }
    for entries in hooks.values():
        for entry in entries:
            entry["hooks"] = [
                hook
                for hook in entry.get("hooks", [])
                if not (
                    hook.get("args", [])[:2] == ["-E", "-s"]
                    and hook.get("args", [""])[-1] in scripts
                )
                and not (
                    hook.get("command") == "sh"
                    and hook.get("args", [])[:1]
                    and hook["args"][0] in scripts
                )
            ]
        entries[:] = [entry for entry in entries if entry.get("hooks")]
    for role, (event, matcher) in ROLES.items():
        key = "CLAUDE_DEV_HOOK_" + role.upper().replace("-", "_")
        if args.uninstall:
            env.pop(key, None)
            continue
        if role in (args.disable or []):
            env[key] = "0"
        if role in (args.enable or []):
            env[key] = "1"
        if env.get(key, os.environ.get(key)) == "0":
            continue
        targets: list[tuple[str, str | None]] = [(event, matcher)]
        if role == "protected-branches":
            targets.append(("UserPromptSubmit", None))
        for event, matcher in targets:
            group = {
                "matcher": matcher,
                "hooks": [
                    {
                        "type": "command",
                        "command": sys.executable,
                        "args": ["-E", "-s", str(root / (role + ".py"))],
                        "timeout": 30,
                        "onFailure": "block",
                    }
                ],
            }
            if matcher is None:
                group.pop("matcher")
            hooks.setdefault(event, []).append(group)
    if args.uninstall:
        data["hooks"] = {event: entries for event, entries in hooks.items() if entries}
        for section in ("hooks", "env"):
            if not data[section]:
                del data[section]
    if json.dumps(data, sort_keys=True) == original:
        return
    with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as temp:
        json.dump(data, temp, indent=2)
        temp.write("\n")
    os.replace(temp.name, path)


if __name__ == "__main__":
    main()
