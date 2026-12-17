# skills

Personal skills and standalone subagents for LLM agents. Each skill lives in its own directory with `SKILL.md` as the entry point.

## Feature development subagents

Copy files from `agents/` into `.claude/agents/` or `~/.claude/agents/` and invoke by name in a new session (standalone, no plugin required):

- [`code-explorer`](agents/code-explorer.md): traces a feature from entry point to result and lists key files.
- [`code-architect`](agents/code-architect.md): recommends one design with file-by-file plan and tests.
- [`code-reviewer`](agents/code-reviewer.md): reviews unstaged changes (or a given scope) via read-only Git inspection, reporting findings with ≥80% confidence.

Adapted from [Anthropic's feature-dev agents](https://github.com/anthropics/claude-plugins-official/tree/03ee161f621d745fa84a4b88e935cebdbf446fd3/plugins/feature-dev/agents) under [Apache-2.0](agents/LICENSE) (include when redistributing).

## Skills

| Directory | Purpose |
|---|---|
| [`axiomatic-design-audit/`](axiomatic-design-audit/SKILL.md) | MIT axiomatic design coupling audit (FR/DP matrix and verdict). |
| [`code-review-page/`](code-review-page/SKILL.md) | Extends [review-walkthrough](https://github.com/trailofbits/skills/tree/main/plugins/review-walkthrough/skills/review-walkthrough) with Chinese explanations, English PR comments, language-aware checks, and abstraction ablation. |
| [`devflow/`](devflow/SKILL.md) | Shared per-repo private workflow across worktrees, age-encrypted local branch, and no-JS browser editor. |
| [`team-onboarding/`](team-onboarding/SKILL.md) | Turns authorized project activity and repo docs into a paste-ready onboarding guide. |
| [`testing-discipline/`](testing-discipline/SKILL.md) | Test-first development with intent tests, real dependencies, and single-decision ablation. |

## System prompt & usage

[`system-prompt.md`](system-prompt.md) holds global Chinese session rules (overridden by project AGENTS.md/CI/Lint; overrides conflicting skills). Copy or link a skill directory into your agent's skills folder.

## Tests & license

Run `devflow` E2E tests (requires git ≥2.31, Python ≥3.10, `age`, `rsync` ≥3.1): `python3 -m unittest discover -s tests/devflow`.

[MIT](LICENSE) except [`agents/`](agents/) ([Apache-2.0](agents/LICENSE)).
