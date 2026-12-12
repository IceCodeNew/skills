from __future__ import annotations

from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[2]
ASSETS = SKILL_DIR / "assets"
CLI = SKILL_DIR / "scripts" / "devflow.py"
FORMAT_REFERENCE = SKILL_DIR / "references" / "format.md"
