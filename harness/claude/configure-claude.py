"""Register independent hooks and preserve each user's enable/disable choices."""

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

CTX = r"mcp__.*__ctx_(?:execute(?:_file)?|batch(?:_execute)?)"
ROLES = {"block-rm": ("PreToolUse", f"Bash|{CTX}"), "require-tmux": ("PreToolUse", f"Bash|{CTX}"), "protected-branches": ("PreToolUse", f"Bash|mcp__.*__merge_pull_request|{CTX}"), "post-edit-check": ("PostToolUse", "Write|Edit")}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--enable", nargs="+", choices=ROLES)
    p.add_argument("--disable", nargs="+", choices=ROLES)
    p.add_argument("--uninstall", action="store_true")
    args = p.parse_args()
    d = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
    path = d / "settings.json"
    if args.uninstall and not path.exists():
        return
    d.mkdir(parents=True, exist_ok=True)
    data = json.loads(path.read_text()) if path.exists() else {}
    orig, hooks, env = json.dumps(data, sort_keys=True), data.setdefault("hooks", {}), data.setdefault("env", {})
    root = Path(__file__).resolve().parents[2] / "hooks"
    scripts = {str(root / (n + ext)) for n in ROLES for ext in (".py", ".sh")}
    for entries in hooks.values():
        for entry in entries:
            entry["hooks"] = [h for h in entry.get("hooks", []) if not (h.get("args", [])[:2] == ["-E", "-s"] and h.get("args", [""])[-1] in scripts) and not (h.get("command") == "sh" and h.get("args", [])[:1] and h["args"][0] in scripts)]
        entries[:] = [e for e in entries if e.get("hooks")]
    for role, (ev, mat) in ROLES.items():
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
        for target_ev, m in [(ev, mat), *(("UserPromptSubmit", None) for _ in (0,) if role == "protected-branches")]:
            grp = {"hooks": [{"type": "command", "command": sys.executable, "args": ["-E", "-s", str(root / f"{role}.py")], "timeout": 30, "onFailure": "block"}]}
            if m is not None:
                grp["matcher"] = m
            hooks.setdefault(target_ev, []).append(grp)
    if args.uninstall:
        data["hooks"] = {ev: es for ev, es in hooks.items() if es}
        for sec in ("hooks", "env"):
            if not data[sec]:
                del data[sec]
    if json.dumps(data, sort_keys=True) == orig:
        return
    with tempfile.NamedTemporaryFile(mode="w", dir=d, delete=False) as tmp:
        json.dump(data, tmp, indent=2)
        tmp.write("\n")
    os.replace(tmp.name, path)


if __name__ == "__main__":
    main()
