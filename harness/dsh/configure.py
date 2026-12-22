import json
import re

from bridge import MCP, command, replace


def configure(directory, python, uninstall):
    config = directory / "safety-hooks.json"
    hook = {"type": "command", "command": command(python, "dsh"), "timeout": 35}
    data = {
        "PreToolUse": [{"matcher": f"^(?:bash|mcp__{MCP})$", "hooks": [hook]}],
        "PostToolUse": [{"matcher": "edit|write|apply_patch", "hooks": [hook]}],
    }
    content = json.dumps(data, indent=2) + "\n"
    if config.exists() and config.read_text() != content:
        raise SystemExit(f"Refusing to overwrite unrelated hooks in {config}")
    # Re-serializing the whole profile can discard comments or change !!js values.
    block = (
        "- insert:\n"
        "    - id: safety-hooks\n"
        '      name: "@deepseek-ai/dsh-hooks-claude-code"\n'
        "      config:\n"
        f"        configPath: {json.dumps(str(config))}\n"
    )
    changes = {}
    for profile in ("desktop", "headless"):
        path = directory / "profiles" / profile / "cordis.patch.yml"
        original = path.read_text() if path.exists() else ""
        remaining = original.replace(block, "")
        if re.search(r"(?m)^\s*- id: safety-hooks\s*$", remaining):
            raise SystemExit(f"A different safety-hooks entry already exists in {path}")
        entries = [
            line.rstrip()
            for line in remaining.splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        if uninstall:
            # dsh refuses to load a patch file that is not a YAML list.
            if remaining != original and not entries:
                remaining += "[]\n"
        else:
            if entries == ["[]"]:
                remaining = re.sub(r"(?m)^\[\][ \t]*\n?", "", remaining)
            elif entries and not entries[0].startswith("- "):
                raise SystemExit(f"Rewrite {path} as an unindented block list first")
            if remaining and not remaining.endswith("\n"):
                remaining += "\n"
            remaining += block
        if remaining != original:
            changes[path] = remaining
    if not uninstall:
        replace(config, content)
    for path, updated in changes.items():
        replace(path, updated)
    if uninstall:
        config.unlink(missing_ok=True)
