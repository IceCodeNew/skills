"""Install or remove safety hooks in one local harness configuration."""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from alma import configure as alma
from dsh import configure as dsh
from pi import configure as pi

HOME = Path.home()
TARGETS = {
    "claude": Path(os.getenv("CLAUDE_CONFIG_DIR", HOME / ".claude")),
    "pi": Path(os.getenv("PI_CODING_AGENT_DIR", HOME / ".pi/agent")),
    "alma": HOME / ".config/alma",
    "dsh": Path(os.getenv("DSH_HOME", HOME / ".dsh")),
}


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
            ["uv", "pip", "install", "--python", python, "bashlex==0.18"], check=True
        )
    if args.host == "claude":
        script = Path(__file__).with_name("claude") / "configure-claude.py"
        cmd = [python, "-E", "-s", script]
        if args.uninstall:
            cmd = [sys.executable, script, "--uninstall"]
        subprocess.run(
            cmd, env={**os.environ, "CLAUDE_CONFIG_DIR": str(directory)}, check=True
        )
    else:
        adapter = {"alma": alma, "dsh": dsh, "pi": pi}[args.host]
        adapter.configure(directory, python, args.uninstall)
    if args.uninstall and marker.is_file():
        shutil.rmtree(venv)


if __name__ == "__main__":
    main()
