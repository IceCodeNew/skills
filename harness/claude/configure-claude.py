"""Register independent hooks and preserve each user's enable/disable choices."""

import argparse
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROLES = {
    "block-rm": ("PreToolUse", r"Bash|mcp__.*__ctx_(?:execute(?:_file)?|batch(?:_execute)?)"),
    "require-tmux": ("PreToolUse", r"Bash|mcp__.*__ctx_(?:execute(?:_file)?|batch(?:_execute)?)"),
    "protected-branches": ("PreToolUse", r"Bash|mcp__.*__merge_pull_request|mcp__.*__ctx_(?:execute(?:_file)?|batch(?:_execute)?)"),
    "post-edit-check": ("PostToolUse", "Write|Edit"),
}


def _replace(path: Path, content: str) -> None:
    # Dotfile managers link settings.json, so write through the link and preserve mode.
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temp:
            temp_path = Path(temp.name)
            temp.write(content)
        if path.exists():
            shutil.copymode(path, temp_path)
        temp_path.replace(path)
    except BaseException:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--enable", nargs="+", choices=ROLES)
    parser.add_argument("--disable", nargs="+", choices=ROLES)
    parser.add_argument("--uninstall", action="store_true")
    args = parser.parse_args()
    directory = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude"))
    path = directory / "settings.json"
    if args.uninstall and not path.exists():
        return
    directory.mkdir(parents=True, exist_ok=True)
    data = json.loads(path.read_text()) if path.exists() else {}
    original = json.dumps(data, sort_keys=True)
    hooks = data.setdefault("hooks", {})
    env = data.setdefault("env", {})
    root = Path(__file__).resolve().parents[2] / "hooks"
    scripts = {str(root / (name + ext)) for name in ROLES for ext in (".py", ".sh")}
    for entries in hooks.values():
        for entry in entries:
            entry["hooks"] = [
                hook
                for hook in entry.get("hooks", [])
                if not (hook.get("args", [])[:2] == ["-E", "-s"] and hook.get("args", [""])[-1] in scripts)
                and not (hook.get("command") == "sh" and hook.get("args", [])[:1] and hook["args"][0] in scripts)
            ]
        entries[:] = [entry for entry in entries if entry.get("hooks")]
    for role, (event, matcher) in ROLES.items():
        key = "CLAUDE_DEV_HOOK_" + role.upper().replace("-", "_")
        if args.uninstall:
            env.pop(key, None)
            continue
        if role in (args.disable or ()):
            env[key] = "0"
        if role in (args.enable or ()):
            env[key] = "1"
        if env.get(key, os.environ.get(key)) == "0":
            continue
        targets: list[tuple[str, str | None]] = [(event, matcher)]
        if role == "protected-branches":
            targets.append(("UserPromptSubmit", None))
        for target_event, target_matcher in targets:
            group = {
                "hooks": [
                    {
                        "type": "command",
                        "command": sys.executable,
                        "args": ["-E", "-s", str(root / f"{role}.py")],
                        "timeout": 30,
                        "onFailure": "block",
                    }
                ]
            }
            if target_matcher is not None:
                group["matcher"] = target_matcher
            hooks.setdefault(target_event, []).append(group)
    data["hooks"] = {ev: entries for ev, entries in hooks.items() if entries}
    for section in ("hooks", "env"):
        if not data[section]:
            del data[section]
    if json.dumps(data, sort_keys=True) == original:
        return
    _replace(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
