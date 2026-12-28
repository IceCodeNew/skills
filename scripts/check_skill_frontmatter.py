#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["pyyaml>=6"]
# ///
import re
import sys
from pathlib import Path

import yaml

REQUIRED_KEYS = ("name", "description", "when_to_use", "dispatch_intent")
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uff01-\uff60]")


def find_problems(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return ["the file must start with a --- line that opens the frontmatter"]
    block, closed, _ = text.removeprefix("---\n").partition("\n---\n")
    if not closed:
        return ["the frontmatter has no closing --- line"]
    try:
        fields = yaml.safe_load(block)
    except yaml.YAMLError as error:
        return [str(error)]
    if not isinstance(fields, dict):
        return ["the frontmatter must be a YAML mapping"]
    if missing := [k for k in REQUIRED_KEYS if not isinstance(fields.get(k), str) or not fields[k].strip()]:
        return [f"{k}: add a non-empty string" for k in missing]

    desc = fields["description"].strip()
    phrases = [p.strip().lower() for p in fields["when_to_use"].split(",")]
    repeated = sorted({p for p in phrases if p and phrases.count(p) > 1})
    checks = (
        (fields["name"] != path.parent.name, f"name: {fields['name']!r} must equal the directory name {path.parent.name!r}"),
        (not 40 <= len(desc) <= 500, f"description: {len(desc)} characters; keep it between 40 and 500"),
        (bool(CJK.search(desc)), "description: write it in English; put trigger phrases in other languages in when_to_use"),
        ("use when" not in desc.lower(), "description: add a 'Use when ...' clause"),
        ("not for" not in desc.lower(), "description: add a 'Not for ...' clause"),
        ("" in phrases, "when_to_use: remove the empty entry between two commas"),
        (bool(repeated), f"when_to_use: remove the repeated phrases {repeated}"),
    )
    return [msg for failed, msg in checks if failed]


def main() -> int:
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path()
    paths = sorted(root.glob("*/SKILL.md"))
    if not paths:
        print(f"no */SKILL.md under {root.resolve()}")
        return 1
    failed = False
    for path in paths:
        problems = find_problems(path)
        print("\n".join(f"{path}: {p}" for p in problems) if problems else f"ok: {path}")
        failed |= bool(problems)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
