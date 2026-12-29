# skills

Personal skills, subagents, global system prompt, and safety hooks for LLM coding agents.
Copy or link any skill directory (`SKILL.md` entry) into your agent's skills folder.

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

These hooks are accident-prevention guardrails for cooperative coding agents, backed by `tree-sitter-bash`.
They do not act as an adversarial security sandbox against scripting runtimes (`python3 -c`, `node -e`) or obscure shell-dialect internals; use OS sandboxes or containers for isolation.
Prerequisites: Python 3 and `uv`, plus `git` and `gh` for branch checks and `@deepseek-ai/dsh-hooks-claude-code` for `dsh`.

| Hook ([`hooks/`](hooks/)) | Behavior |
| --- | --- |
| `block-rm` | Rejects shell `rm` across permission modes; directs callers to `trash-put` or `trash`. |
| `protected-branches` | Blocks protected pushes without a [push grant](#authorize-a-protected-push). Claude Code bypass mode accepts `允许合并 PR #12` for merges. Other harnesses block recognized merges. |
| `require-tmux` | Keeps common development servers inside a `tmux` session. |
| `post-edit-check` | Runs bounded file-local diagnostics (`ruff`, `oxlint`, `rustfmt`, `gofmt`) after edits. |

### Authorize a protected push

In Claude Code or Alma, send one instruction as a standalone text message. Existing Alma installations need to rerun `python3 harness/install.py alma` and restart Alma to register the message hook.

| Message | Scope |
| --- | --- |
| `允许 push main 分支` | The workspace's `origin` push destination, branch `main`. |
| `允许 push main 分支 到 fork` | The push destination of the workspace's `fork` remote. |
| `允许 push release/v2 分支 到 owner/repo` | Branch `release/v2` in `github.com/owner/repo`, including from another checkout. |
| `撤销 push main 分支` | Revoke `main` for every destination in this session. |
| `撤销所有推送授权` | Revoke all push grants in this session. |

For example, after granting `main` on `fork`, the agent can run `git -C '/path/to/checkout' push fork main:refs/heads/main` as a standalone command. The hook resolves the remote again in that checkout. The host, repository and case-sensitive branch must match the grant.

Grants last until revoked within the same session or Alma thread. They cover ordinary pushes to one branch at one destination. They exclude force pushes, deletions, bulk updates and PR merges. GitHub still enforces its own branch rules.

The hooks trust the host's user-message events. Alma does not distinguish automated text from typed text in this event, so use grants only in threads with trusted senders. Pi and dsh have no grant intake and continue to block protected pushes.

## Subagents and system prompt

- **Subagents** ([`agents/`](agents/), [Apache-2.0](agents/LICENSE)): copy [`code-explorer`](agents/code-explorer.md), [`code-architect`](agents/code-architect.md), and [`code-reviewer`](agents/code-reviewer.md) into `.claude/agents/` or `~/.claude/agents/`, then restart Claude Code.
  Adapted from Anthropic's [`feature-dev/agents`](https://github.com/anthropics/claude-plugins-official/tree/03ee161f621d745fa84a4b88e935cebdbf446fd3/plugins/feature-dev/agents).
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
