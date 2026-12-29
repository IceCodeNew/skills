# Run the checks

Run the checks for the files you changed from the repository root. The [Skills workflow](.github/workflows/skills.yml) specifies the CI environment for each suite.

## Skill metadata

```sh
uv run --script scripts/check_skill_frontmatter.py
uv run --no-project --python 3.13 --with pyyaml python -B -m unittest discover -s tests/skills
```

## Safety hooks and adapters

Use the Node.js version in the workflow’s `hooks` job for the Pi extension tests.

```sh
uv run --no-project --python 3.13 --with tree-sitter==0.27.0 --with tree-sitter-bash==0.25.1 \
  --with pyyaml --with ruff --with trash-cli python -B -m unittest discover -s tests/hooks
```

## Devflow

Install Git 2.31 or later, Python 3.10 or later, `age`, and GNU `rsync` 3.1 or later.

```sh
python3 -m unittest discover -s tests/devflow
```
