# skills

Personal skills, subagent definitions, a shared system prompt, and safety hooks for LLM coding agents. Each skill lives in its own directory with `SKILL.md` as the entry point.

## Use a skill

Copy or link a skill directory into your agent's skills folder. The agent reads `SKILL.md` at session start and applies the skill when a task matches its `description` or `when_to_use` triggers.

## Skills

| Directory | What it does |
|---|---|
| [`axiomatic-design-audit/`](axiomatic-design-audit/SKILL.md) | Audits coupling with MIT axiomatic design by mapping functional requirements to design parameters and classifying the design matrix. |
| [`code-review-page/`](code-review-page/SKILL.md) | Composes [`i-see-n`](i-see-n/SKILL.md) and [`review-walkthrough`](https://github.com/trailofbits/skills/blob/main/plugins/review-walkthrough/skills/review-walkthrough/SKILL.md) into a two-phase interactive HTML walkthrough with Chinese explanations and English PR comments. |
| [`devflow/`](devflow/SKILL.md) | Sets up a private, age-encrypted Git development workflow shared across worktrees, with a zero-JavaScript browser editor. |
| [`doc-coauthoring/`](doc-coauthoring/SKILL.md) | Guides collaborative technical document authoring from local context through blind-reader testing and in-place polish. Adapted from [`anthropics/skills`](https://github.com/anthropics/skills/blob/00756142ab04c82a447693cf373c4e0c554d1005/skills/doc-coauthoring/SKILL.md). |
| [`i-see-n/`](i-see-n/SKILL.md) | Routes read-only code reviews and `fast`-profile development across isolated [`profiles/`](i-see-n/profiles/) (`fast`, `review`, `deep`) and [`languages/`](i-see-n/languages/) modules. |
| [`team-onboarding/`](team-onboarding/SKILL.md) | Turns recent repository activity and instructions into a teammate setup guide with a first task. |
| [`testing-discipline/`](testing-discipline/SKILL.md) | Guides intent, oracle, and mutant-verified testing with real dependencies, evaluation hygiene, and single-variable ablation experiments. |

## Safety hooks

The [hooks](hooks/) guard against common mistakes. **This is not a sandbox** — scripts whose contents the hooks cannot inspect can still run.

| Hook | Policy |
|---|---|
| `block-rm` | Denies shell `rm` and suggests `trash-put -- <path>` (or `trash <path>`). |
| `protected-branches` | Denies direct pushes to protected branches. In Claude Code bypass mode, protected PR merges require a separate user message (`允许合并 PR #12`); other harnesses block recognized merges. |
| `require-tmux` | Keeps common development servers inside `tmux`. |
| `post-edit-check` | Runs locally installed `ruff`, `oxlint`, `rustfmt`, or `gofmt` after edits. |

Install from this checkout with Python 3 and `uv` on `PATH` (keep the checkout in place and restart the harness; branch checks require `git` and authenticated `gh`):

| Harness | Command |
|---|---|
| Claude Code | `python3 harness/install.py claude` |
| Pi | `python3 harness/install.py pi` |
| Alma | `python3 harness/install.py alma` |
| dsh | `python3 harness/install.py dsh` |

Pass `--uninstall` to remove hooks and `--config-dir DIR` to target a custom profile directory. Alma logs the deny reason and shows the agent a generic cancellation; dsh profiles require `@deepseek-ai/dsh-hooks-claude-code`.

## Feature development subagents

Copy any file from `agents/` into `.claude/agents/` (project) or `~/.claude/agents/` (global) and restart Claude Code. Adapted from [Anthropic's feature-dev agents](https://github.com/anthropics/claude-plugins-official/tree/03ee161f621d745fa84a4b88e935cebdbf446fd3/plugins/feature-dev/agents) under [Apache License 2.0](agents/LICENSE).

- [`code-explorer`](agents/code-explorer.md): traces a feature end to end and lists files to read first.
- [`code-architect`](agents/code-architect.md): recommends one design with file changes, steps, and tests.
- [`code-reviewer`](agents/code-reviewer.md): reviews unstaged changes or a requested scope at >= 80% confidence.

## System prompt

[`system-prompt.md`](system-prompt.md) holds the shared Chinese global rules (execution boundaries, testing, architecture, comments, commits, deliverables, writing). Project-level rules (`AGENTS.md`, CI, lint) override it; it overrides conflicting skill rules.

## Tests

```bash
python3 -m unittest discover -s tests/devflow
uv run --no-project --python 3.13 --with bashlex==0.18 --with pyyaml --with ruff --with trash-cli python -B -m unittest discover -s tests/hooks
```

`tests/devflow` requires Git >= 2.31, Python >= 3.10, `age`, and `rsync` >= 3.1 on `PATH`.

## License

[MIT](LICENSE), except [`agents/`](agents/) which is licensed under [Apache License 2.0](agents/LICENSE).
