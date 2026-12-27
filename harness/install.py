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

HOME, HERE = Path.home(), Path(__file__).resolve().parent
POLICY = HERE / "policy-cli.py"
MCP = r".+__(?:merge_pull_request|ctx_(?:execute(?:_file)?|batch(?:_execute)?))"
TARGETS = {
    "claude": Path(os.getenv("CLAUDE_CONFIG_DIR", HOME / ".claude")),
    "pi": Path(os.getenv("PI_CODING_AGENT_DIR", HOME / ".pi/agent")),
    "alma": HOME / ".config/alma",
    "dsh": Path(os.getenv("DSH_HOME", HOME / ".dsh")),
}


def replace(path, content):
    if path.exists() and path.read_text() == content:
        return
    path = path.resolve()  # Write through symlinks managed by dotfile tools.
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
        tmp.write(content)
    if path.exists():
        shutil.copymode(path, tmp.name)
    Path(tmp.name).replace(path)


def _alma(d, py, uninstall):
    path, cmd = d / "hooks.json", shlex.join([str(py), "-E", "-s", str(POLICY), "--host", "alma"])
    data = json.loads(path.read_text()) if path.exists() else {}
    hooks = data.setdefault("hooks", {})
    for ev, mat in (("tool.willExecute", f"^(?:Bash|{MCP})$"), ("tool.didExecute", "^(?:Write|Edit)$")):
        grps = [{**g, "hooks": rem} if len(rem) != len(g.get("hooks", [])) else g for g in hooks.get(ev, []) if (rem := [i for i in g.get("hooks", []) if i.get("command") != cmd])]
        if not uninstall:
            grps.append({"matcher": mat, "hooks": [{"command": cmd, "timeout": 35000, "enabled": True}]})
        if grps:
            hooks[ev] = grps
        else:
            hooks.pop(ev, None)
    if not hooks:
        data.pop("hooks")
    if data or path.exists():
        replace(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def _dsh(d, py, uninstall):
    cfg = d / "safety-hooks.json"
    hook = {"type": "command", "command": shlex.join([str(py), "-E", "-s", str(POLICY), "--host", "dsh"]), "timeout": 35}
    content = json.dumps({"PreToolUse": [{"matcher": f"^(?:bash|mcp__{MCP})$", "hooks": [hook]}], "PostToolUse": [{"matcher": "edit|write|apply_patch", "hooks": [hook]}]}, indent=2) + "\n"
    if cfg.exists() and cfg.read_text() != content:
        raise SystemExit(f"Refusing to overwrite unrelated hooks in {cfg}")
    block = f'- insert:\n    - id: safety-hooks\n      name: "@deepseek-ai/dsh-hooks-claude-code"\n      config:\n        configPath: {json.dumps(str(cfg))}\n'
    changes = {}
    for prof in ("desktop", "headless"):
        p = d / "profiles" / prof / "cordis.patch.yml"
        orig = p.read_text() if p.exists() else ""
        rem = orig.replace(block, "")
        if re.search(r"(?m)^\s*- id: safety-hooks\s*$", rem):
            raise SystemExit(f"A different safety-hooks entry already exists in {p}")
        entries = [ln.rstrip() for ln in rem.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        if uninstall:
            if rem != orig and not entries:
                rem += "[]\n"  # dsh refuses a non-list patch file.
        else:
            if entries == ["[]"]:
                rem = re.sub(r"(?m)^\[\][ \t]*\n?", "", rem)
            elif entries and not entries[0].startswith("- "):
                raise SystemExit(f"Rewrite {p} as an unindented block list first")
            rem += ("\n" if rem and not rem.endswith("\n") else "") + block
        if rem != orig:
            changes[p] = rem
    if not uninstall:
        replace(cfg, content)
    for p, upd in changes.items():
        replace(p, upd)
    if uninstall:
        cfg.unlink(missing_ok=True)


def _pi(d, py, uninstall):
    entry = d / "extensions/pi-safety.ts"
    content = f"import {{ safetyHooks }} from {json.dumps(str((HERE / 'pi/pi-safety.ts').resolve()))};\nexport const hooks = safetyHooks({json.dumps(str(py))}, {json.dumps(str(POLICY))});\nexport default hooks.register;\n"
    if entry.exists() and entry.read_text() != content:
        raise SystemExit(f"Refusing to replace an unrelated extension at {entry}")
    entry.unlink(missing_ok=True) if uninstall else replace(entry, content)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("host", choices=TARGETS)
    p.add_argument("--config-dir", type=Path)
    p.add_argument("--uninstall", action="store_true")
    args = p.parse_args()
    d = (args.config_dir or TARGETS[args.host]).expanduser().resolve()
    venv = d / "safety-hooks-venv"
    marker, py = venv / ".managed-by-safety-hooks", venv / "bin/python"
    if not args.uninstall:
        if not venv.exists():
            subprocess.run(["uv", "venv", "--python", "3.13", venv], check=True)
            marker.touch()
        if not marker.is_file():
            raise SystemExit(f"Refusing to modify an unrelated environment at {venv}")
        subprocess.run(["uv", "pip", "install", "--python", py, "bashlex==0.18"], check=True)
    if args.host == "claude":
        script = HERE / "claude/configure-claude.py"
        subprocess.run([sys.executable, script, "--uninstall"] if args.uninstall else [py, "-E", "-s", script], env={**os.environ, "CLAUDE_CONFIG_DIR": str(d)}, check=True)
    else:
        {"alma": _alma, "dsh": _dsh, "pi": _pi}[args.host](d, py, args.uninstall)
    if args.uninstall and marker.is_file():
        shutil.rmtree(venv)


if __name__ == "__main__":
    main()
