# skills

Personal skills, subagents, global system prompt, and safety hooks for LLM coding agents. Copy or link any skill directory (`SKILL.md` entry) into your agent's skills folder.

## Skills

| Skill | Purpose |
| --- | --- |
| [`axiomatic-design-audit/`](axiomatic-design-audit/SKILL.md) | MIT axiomatic design FR × DP coupling audit. |
| [`code-review-page/`](code-review-page/SKILL.md) | Two-phase HTML walkthrough composing [`i-see-n`](i-see-n/SKILL.md) and [`review-walkthrough`](https://github.com/trailofbits/skills/blob/main/plugins/review-walkthrough/skills/review-walkthrough/SKILL.md). |
| [`devflow/`](devflow/SKILL.md) | Age-encrypted private per-repo workflow across worktrees with a no-JS editor. |
| [`doc-coauthoring/`](doc-coauthoring/SKILL.md) | Four-stage technical doc co-authoring (adapted from [`anthropics/skills`](https://github.com/anthropics/skills/blob/00756142ab04c82a447693cf373c4e0c554d1005/skills/doc-coauthoring/SKILL.md)). |
| [`i-see-n/`](i-see-n/SKILL.md) | Routed review and `fast`-profile development via [`profiles/`](i-see-n/profiles/) and [`languages/`](i-see-n/languages/). |
| [`team-onboarding/`](team-onboarding/SKILL.md) | Paste-ready teammate setup and first-task guide from repo docs and authorized activity. |
| [`testing-discipline/`](testing-discipline/SKILL.md) | Intent, oracle, and mutant-verified testing with real dependencies, eval hygiene, and ablation. |

## Safety hooks

Install from a local checkout (keep the checkout in place because hooks point directly to it, then restart your harness):

```bash
python3 harness/install.py <claude|pi|alma|dsh> [--config-dir DIR] [--uninstall]
```

These hooks are accident-prevention guardrails for cooperative coding agents, backed by `tree-sitter-bash`; they do not serve as an adversarial security sandbox against arbitrary scripting runtimes (`python3 -c`, `node -e`) or obscure shell-dialect internals (use OS sandboxes or containers for isolation). Prerequisites: Python 3 and `uv`, plus `git` and `gh` for branch checks and `@deepseek-ai/dsh-hooks-claude-code` for `dsh`.

| Hook ([`hooks/`](hooks/)) | Behavior |
| --- | --- |
| `block-rm` | Rejects shell `rm` across permission modes; directs callers to `trash-put` or `trash`. |
| `protected-branches` | Blocks direct pushes to default/protected branches and unauthorized PR merges (Claude Code bypass mode accepts a separate user message `允许合并 PR #12`; other harnesses block recognized merges). |
| `require-tmux` | Keeps long-running dev servers inside a `tmux` session. |
| `post-edit-check` | Runs bounded file-local diagnostics (`ruff`, `oxlint`, `rustfmt`, `gofmt`) after edits. |

## Subagents and system prompt

- **Subagents** ([`agents/`](agents/), [Apache-2.0](agents/LICENSE), adapted from Anthropic's [`feature-dev/agents`](https://github.com/anthropics/claude-plugins-official/tree/03ee161f621d745fa84a4b88e935cebdbf446fd3/plugins/feature-dev/agents)): copy [`code-explorer`](agents/code-explorer.md), [`code-architect`](agents/code-architect.md), and [`code-reviewer`](agents/code-reviewer.md) into `.claude/agents/` or `~/.claude/agents/`, then restart Claude Code.
- **System prompt**: [`system-prompt.md`](system-prompt.md) (project rules override it; it overrides individual skills).

## Tests

```bash
uv run --script scripts/check_skill_frontmatter.py
uv run --no-project --python 3.13 --with pyyaml python -B -m unittest discover -s tests/skills
python3 -m unittest discover -s tests/devflow
uv run --no-project --python 3.13 --with tree-sitter==0.27.0 --with tree-sitter-bash==0.25.1 --with pyyaml --with ruff --with trash-cli python -B -m unittest discover -s tests/hooks
```

`tests/devflow` requires Git ≥ 2.31, Python ≥ 3.10, `age`, and GNU `rsync` ≥ 3.1.

## License

[MIT](LICENSE), except [`agents/`](agents/) ([Apache-2.0](agents/LICENSE)).
