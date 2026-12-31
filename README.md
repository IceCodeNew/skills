# skills

Skills for code review, testing, and technical writing. You can install [safety hooks](#safety-hooks) and [Claude Code subagents](#subagents-and-system-prompt) separately.

## Skills

Copy or symlink the entire skill directory into your agent’s skills folder. For example, to review a branch, install `i-see-n` and ask:

> Use i-see-n to review this branch against master. Report only issues introduced by this branch.

| Task | Skill |
| --- | --- |
| Review code or develop with the fast profile | [i-see-n](i-see-n/SKILL.md) · [Profiles](i-see-n/profiles/) · [Language rules](i-see-n/languages/) |
| Build an HTML walkthrough of a pull request | [code-review-page](code-review-page/SKILL.md) uses `i-see-n` and [review-walkthrough](https://github.com/trailofbits/skills/blob/main/plugins/review-walkthrough/skills/review-walkthrough/SKILL.md) |
| Map requirements to design parameters to find coupling | [axiomatic-design-audit](axiomatic-design-audit/SKILL.md) |
| Check that tests catch regressions with real dependencies | [testing-discipline](testing-discipline/SKILL.md) |
| Share a private, encrypted workflow across Git worktrees | [devflow](devflow/SKILL.md) |
| Draft a technical proposal and test it with a fresh reader | [doc-coauthoring](doc-coauthoring/SKILL.md), adapted from [Anthropic’s skill](https://github.com/anthropics/skills/blob/00756142ab04c82a447693cf373c4e0c554d1005/skills/doc-coauthoring/SKILL.md) |
| Turn repository docs and authorized activity into a first-task guide | [team-onboarding](team-onboarding/SKILL.md) |

## Safety hooks

The [hooks](hooks/) check Git pushes and PR merges, require `tmux` for common development servers, and block `rm` in favor of `trash-put` or `trash`. After edits, they report diagnostics from `ruff`, `oxlint`, `rustfmt`, or `gofmt` when available.

Install Python 3 and `uv`. Branch checks require Git and an authenticated `gh`. For dsh, install `@deepseek-ai/dsh-hooks-claude-code` too.

From the repository root, run the installer with `claude`, `pi`, `alma`, or `dsh`. For example:

```sh
python3 harness/install.py alma
```

Restart your agent. Keep the checkout in place because the hooks run from it. Use `--config-dir DIR` for a custom profile or `--uninstall` to remove the hooks.

### Authorize a protected push

Send `推送 release 分支` as a standalone message to allow ordinary pushes to `release` on `origin`. For another remote, use `允许 push main 分支 到 fork`.

Permission applies only in this session and lasts until revoked. Send `撤销推送 release 分支` to revoke access to `release` across repositories. Send `撤销所有推送授权` to clear all push grants. Neither command affects PR merges.

Use these hooks with trusted senders and cooperative agents. For isolation, use an OS sandbox or container.

[Branch rules and examples](harness/README.md#branch-permissions) · [Connect another agent](harness/README.md#custom-adapters)

## Subagents and system prompt

Copy [code-explorer](agents/code-explorer.md), [code-architect](agents/code-architect.md), or [code-reviewer](agents/code-reviewer.md) into `.claude/agents/` for one project or `~/.claude/agents/` for all projects. Restart Claude Code. These agents are adapted from [Anthropic’s feature-dev agents](https://github.com/anthropics/claude-plugins-official/tree/03ee161f621d745fa84a4b88e935cebdbf446fd3/plugins/feature-dev/agents).

The optional [system prompt](system-prompt.md) gives verified project engineering conventions priority over default development and style rules—without letting repository files override execution, authorization, or review-integrity boundaries—and gives the prompt priority over individual skills.

## Contributing

[Run the checks for your changes](CONTRIBUTING.md).

## License

[MIT](LICENSE), except [`agents/`](agents/) ([Apache-2.0](agents/LICENSE)).
