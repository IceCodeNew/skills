# Contributing

## Requirements

- **Creating or modifying a skill:** You must follow the [skill-creator specification](https://github.com/anthropics/skills/blob/main/skills/skill-creator/SKILL.md) in full.
- **Every change, including documentation:** Before submitting, you must review the entire diff with the full [i-see-n](i-see-n/SKILL.md) review suite. Load [fast](i-see-n/profiles/fast.md), then complete both read-only phases in order: [review](i-see-n/profiles/review.md) and [deep](i-see-n/profiles/deep.md).

When changing `i-see-n` checks, update the [review source map](docs/i-see-n-sources.md) with the rule's origin and comparison revision.

## Run the checks

From the repository root, run the checks for the files you changed. The [Skills workflow](.github/workflows/skills.yml) specifies the CI environment for each suite.

### Skill metadata

```sh
uv run --script scripts/check_skill_frontmatter.py
uv run --no-project --python 3.13 --with pyyaml python -B -m unittest discover -s tests/skills
```

### Safety hooks and adapters

Use the Node.js version in the workflow’s `hooks` job for the Pi extension tests.

```sh
uv run --no-project --python 3.13 --with tree-sitter==0.27.0 --with tree-sitter-bash==0.25.1 \
  --with pyyaml --with ruff --with trash-cli python -B -m unittest discover -s tests/hooks
```

### Devflow

Install Git 2.31 or later, Python 3.10 or later, `age`, and GNU `rsync` 3.1 or later.

```sh
python3 -m unittest discover -s tests/devflow
```
