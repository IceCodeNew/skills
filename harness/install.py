"""Install or remove safety hooks in one local harness configuration."""

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HOME = Path.home()
HERE = Path(__file__).resolve().parent
POLICY = HERE / "policy-cli.py"
MCP = r".+__(?:merge_pull_request|ctx_(?:execute(?:_file)?|batch(?:_execute)?))"
TARGETS = {
    "claude": Path(os.getenv("CLAUDE_CONFIG_DIR") or (HOME / ".claude")),
    "pi": Path(os.getenv("PI_CODING_AGENT_DIR") or (HOME / ".pi/agent")),
    "alma": HOME / ".config/alma",
    "dsh": Path(os.getenv("DSH_HOME") or (HOME / ".dsh")),
}


def replace(path, content):
    if path.exists() and path.read_text() == content:
        return
    # Dotfile managers link these files, so write through the link.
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


def _configure_alma(directory, python, uninstall):
    path = directory / "hooks.json"
    data = json.loads(path.read_text()) if path.exists() else {}
    hooks = data.setdefault("hooks", {})
    run_cmd = shlex.join([str(python), "-E", "-s", str(POLICY), "--host", "alma"])
    for event, matcher in (
        ("chat.message.willSend", r"^(?:(?:允许|撤销|推送|push )[^\r\n]*分支|撤销所有推送授权)"),
        ("chat.system.transform", "^$"),
        ("tool.willExecute", f"^(?:Bash|{MCP})$"),
        ("tool.didExecute", "^(?:Write|Edit)$"),
    ):
        groups = []
        for group in hooks.get(event, []):
            commands = group.get("hooks", [])
            remaining = [item for item in commands if item.get("command") != run_cmd]
            if len(remaining) == len(commands):
                groups.append(group)
            elif remaining:
                groups.append({**group, "hooks": remaining})
        if not uninstall:
            groups.append({"matcher": matcher, "hooks": [{"command": run_cmd, "timeout": 35000, "enabled": True}]})
        if groups:
            hooks[event] = groups
        else:
            hooks.pop(event, None)
    if not hooks:
        data.pop("hooks")
    if data or path.exists():
        replace(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def _configure_dsh(directory, python, uninstall):
    config = directory / "safety-hooks.json"
    hook = {"type": "command", "command": shlex.join([str(python), "-E", "-s", str(POLICY), "--host", "dsh"]), "timeout": 35}
    tool_hooks = {
        "PreToolUse": [{"matcher": f"^(?:bash|mcp__{MCP})$", "hooks": [hook]}],
        "PostToolUse": [{"matcher": "^(?:edit|write|apply_patch)$", "hooks": [hook]}],
    }
    content = json.dumps({**tool_hooks, "UserPromptSubmit": [{"hooks": [hook]}]}, indent=2) + "\n"
    # Only migrate the exact tool-only config written by the previous installer.
    if config.exists() and config.read_text() not in (content, json.dumps(tool_hooks, indent=2) + "\n"):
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
        entries = [line.rstrip() for line in remaining.splitlines() if line.strip() and not line.lstrip().startswith("#")]
        if uninstall:
            # dsh refuses to load a patch file that is not a YAML list.
            if remaining != original and not entries:
                remaining += "[]\n"
        else:
            if entries == ["[]"]:
                remaining = re.sub(r"(?m)^\[\][ \t]*\n?", "", remaining)
            elif entries and not entries[0].startswith("- "):
                raise SystemExit(f"Rewrite {path} as an unindented block list first")
            remaining += ("\n" if remaining and not remaining.endswith("\n") else "") + block
        if remaining != original:
            changes[path] = remaining
    if not uninstall:
        replace(config, content)
    for path, updated in changes.items():
        replace(path, updated)
    if uninstall:
        config.unlink(missing_ok=True)


def _configure_pi(directory, python, uninstall):
    entry = directory / "extensions/pi-safety.ts"
    content = (
        f"import {{ safetyHooks }} from {json.dumps(str((HERE / 'pi/pi-safety.ts').resolve()))};\n"
        f"export const hooks = safetyHooks({json.dumps(str(python))}, {json.dumps(str(POLICY))});\n"
        "export default hooks.register;\n"
    )
    if entry.exists() and entry.read_text() != content:
        raise SystemExit(f"Refusing to replace an unrelated extension at {entry}")
    if uninstall:
        entry.unlink(missing_ok=True)
    else:
        replace(entry, content)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", choices=TARGETS)
    parser.add_argument("--config-dir", type=Path)
    parser.add_argument("--uninstall", action="store_true")
    args = parser.parse_args()
    directory = (args.config_dir or TARGETS[args.host]).expanduser().resolve()
    venv = directory / "safety-hooks-venv"
    marker = venv / ".managed-by-safety-hooks"
    python = venv / "bin/python"
    if not args.uninstall:
        if not venv.exists():
            subprocess.run(["uv", "venv", "--python", "3.13", venv], check=True)
            marker.touch()
        if not marker.is_file():
            raise SystemExit(f"Refusing to modify an unrelated environment at {venv}")
        subprocess.run(
            ["uv", "pip", "install", "--python", python, "tree-sitter==0.27.0", "tree-sitter-bash==0.25.1"],
            check=True,
        )
    if args.host == "claude":
        script = HERE / "claude/configure-claude.py"
        cmd = [sys.executable, script, "--uninstall"] if args.uninstall else [python, "-E", "-s", script]
        subprocess.run(cmd, env={**os.environ, "CLAUDE_CONFIG_DIR": str(directory)}, check=True)
    else:
        {"alma": _configure_alma, "dsh": _configure_dsh, "pi": _configure_pi}[args.host](directory, python, args.uninstall)
    if args.uninstall and marker.is_file():
        shutil.rmtree(venv)


if __name__ == "__main__":
    main()
