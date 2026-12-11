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
DESCRIPTION_MIN = 40
DESCRIPTION_MAX = 500
CJK = re.compile(r"[぀-ヿ㐀-䶿一-鿿가-힯！-｠]")


def read_frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise ValueError(
            "the file must start with a --- line that opens the frontmatter"
        )
    block, closed, _ = text.removeprefix("---\n").partition("\n---\n")
    if not closed:
        raise ValueError("the frontmatter has no closing --- line")
    fields = yaml.safe_load(block)
    if not isinstance(fields, dict):
        raise ValueError("the frontmatter must be a YAML mapping")
    return fields


def find_problems(path: Path) -> list[str]:
    try:
        fields = read_frontmatter(path)
    except (ValueError, yaml.YAMLError) as error:
        return [str(error)]

    missing = [
        key
        for key in REQUIRED_KEYS
        if not isinstance(fields.get(key), str) or not fields[key].strip()
    ]
    if missing:
        return [f"{key}: add a non-empty string" for key in missing]

    problems = []
    if fields["name"] != path.parent.name:
        problems.append(
            f"name: {fields['name']!r} must equal the directory name "
            f"{path.parent.name!r}"
        )

    description = fields["description"].strip()
    if not DESCRIPTION_MIN <= len(description) <= DESCRIPTION_MAX:
        problems.append(
            f"description: {len(description)} characters; keep it between "
            f"{DESCRIPTION_MIN} and {DESCRIPTION_MAX}"
        )
    if CJK.search(description):
        problems.append(
            "description: write it in English; "
            "put trigger phrases in other languages in when_to_use"
        )
    if "use when" not in description.lower():
        problems.append("description: add a 'Use when ...' clause")
    if "not for" not in description.lower():
        problems.append("description: add a 'Not for ...' clause")

    phrases = [phrase.strip().lower() for phrase in fields["when_to_use"].split(",")]
    if "" in phrases:
        problems.append("when_to_use: remove the empty entry between two commas")
    repeated = sorted(
        {phrase for phrase in phrases if phrase and phrases.count(phrase) > 1}
    )
    if repeated:
        problems.append(f"when_to_use: remove the repeated phrases {repeated}")
    return problems


def main() -> int:
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path()
    paths = sorted(root.glob("*/SKILL.md"))
    if not paths:
        print(f"no */SKILL.md under {root.resolve()}")
        return 1

    failed = False
    for path in paths:
        problems = find_problems(path)
        for problem in problems:
            print(f"{path}: {problem}")
        failed = failed or bool(problems)
        if not problems:
            print(f"ok: {path}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
