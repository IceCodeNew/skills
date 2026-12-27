#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["pyyaml>=6"]
# ///
import re
import sys
from pathlib import Path

import yaml

REQUIRED = ("name", "description", "when_to_use", "dispatch_intent")
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uff01-\uff60]")


def find_problems(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return ["missing opening ---"]
    block, closed, _ = text.removeprefix("---\n").partition("\n---\n")
    if not closed:
        return ["missing closing ---"]
    try:
        fields = yaml.safe_load(block)
    except yaml.YAMLError as err:
        return [str(err)]
    if not isinstance(fields, dict):
        return ["frontmatter must be a YAML mapping"]
    if missing := [k for k in REQUIRED if not isinstance(fields.get(k), str) or not fields[k].strip()]:
        return [f"{k}: add a non-empty string" for k in missing]
    desc, phrases = fields["description"].strip(), [p.strip().lower() for p in fields["when_to_use"].split(",")]
    rep = sorted({p for p in phrases if p and phrases.count(p) > 1})
    return [msg for bad, msg in (
        (fields["name"] != path.parent.name, f"name {fields['name']!r} != {path.parent.name!r}"),
        (not 40 <= len(desc) <= 500, f"description: {len(desc)} chars (keep 40..500)"),
        (bool(CJK.search(desc)), "description must be English"),
        ("use when" not in desc.lower(), "description missing 'Use when'"),
        ("not for" not in desc.lower(), "description missing 'Not for'"),
        ("" in phrases, "when_to_use has empty entry"),
        (bool(rep), f"when_to_use repeated: {rep}"),
    ) if bad]


def main() -> int:
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path()
    if not (paths := sorted(root.glob("*/SKILL.md"))):
        return print(f"no */SKILL.md under {root.resolve()}") or 1
    failed = False
    for p in paths:
        probs = find_problems(p)
        print("\n".join(f"{p}: {m}" for m in probs) if probs else f"ok: {p}")
        failed |= bool(probs)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
