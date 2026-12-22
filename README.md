# skills

Personal skills for LLM agents. One directory holds one skill, and the `SKILL.md` in that directory is the entry point.

## Feature development subagents

Copy any of these Markdown files into `.claude/agents/` in a project or `~/.claude/agents/` for all projects. Start a new Claude Code session and ask for the agent by name. Each works independently without the feature-dev plugin.

- [`code-explorer`](agents/code-explorer.md) traces a feature from its entry point to its result and lists the files to read first.
- [`code-architect`](agents/code-architect.md) recommends one design and maps it to files, implementation steps and tests.
- [`code-reviewer`](agents/code-reviewer.md) checks unstaged changes by default or reviews a scope you specify. It uses Bash for Git inspection and reports findings with at least 80% confidence.

These definitions adapt [Anthropic’s feature-dev agents](https://github.com/anthropics/claude-plugins-official/tree/03ee161f621d745fa84a4b88e935cebdbf446fd3/plugins/feature-dev/agents). The files in `agents/` use the [Apache License 2.0](agents/LICENSE). Include that license when redistributing them.

## Skills

| Directory | What it does |
|---|---|
| [`axiomatic-design-audit/`](axiomatic-design-audit/SKILL.md) | Audits a codebase with MIT axiomatic design: extracts functional requirements, maps each one to a design parameter, builds the design matrix, and classifies the design as uncoupled, decoupled, or coupled. |
| [`code-review-page/`](code-review-page/SKILL.md) | Composes [`i-see-n`](i-see-n/SKILL.md) and [`review-walkthrough`](https://github.com/trailofbits/skills/blob/main/plugins/review-walkthrough/skills/review-walkthrough/SKILL.md) into a two-phase interactive HTML walkthrough with Chinese explanations, English PR comments, project context and verification steps. Uses the upstream HTML page and its PR comment export unchanged. |
| [`devflow/`](devflow/SKILL.md) | Sets up a private development workflow that agent sessions share across a repository’s worktrees. Edit stages, task types and failure paths in a browser without JavaScript. An age-encrypted local Git branch stores the history. |
| [`doc-coauthoring/`](doc-coauthoring/SKILL.md) | Guides collaborative document authoring from local context: gathers evidence, drafts section by section, tests with a blind reader, and polishes in place with installed `writing-*` and `write` skills. Adapted from [`anthropics/skills/skills/doc-coauthoring`](https://github.com/anthropics/skills/blob/00756142ab04c82a447693cf373c4e0c554d1005/skills/doc-coauthoring/SKILL.md) (`00756142ab04c82a447693cf373c4e0c554d1005`). |
| [`i-see-n/`](i-see-n/SKILL.md) | Guides read-only code reviews across languages with `fast` and `deep` skill suites, scope, contract, boundary and recovery checks, complexity deltas and ablation. Its `fast` suite also guides code and documentation development. |
| [`team-onboarding/`](team-onboarding/SKILL.md) | Turns recent project activity and repository instructions into a teammate’s setup guide with a first task and expected results. |
| [`testing-discipline/`](testing-discipline/SKILL.md) | Guides testing settled behavior with intent tests and real dependencies. Test one design decision at a time. Remove abstractions separately unless they implement the same decision and cannot be removed independently. |

## System prompt

[`system-prompt.md`](system-prompt.md) holds the global rules every session starts with, written in Chinese: execution boundaries and evidence, code generation and tests, architecture and interfaces, comments, commits, deliverables, and language and writing. A project's explicit requirements, such as its AGENTS.md, CI, and lint configuration, override these rules. Where a skill's instructions conflict with these rules, these rules win.

## Use a skill

Copy or link the skill's directory into the skills folder of your agent. The agent reads `SKILL.md` at the start of a session and applies the skill when a task matches its `description` or the trigger phrases in its `when_to_use`.

## Hooks

These [hooks](hooks/) guard against accidents. **This is not a sandbox.** Scripts whose contents the hooks cannot see can still run.

- `block-rm` blocks shell `rm` and suggests `trash-put -- <path>` when available, otherwise `trash <path>`.
- `protected-branches` blocks protected pushes. In Claude Code’s bypass mode, protected merges need a separate user message such as `允许合并 PR #12`. The other adapters block recognized merges and leave them to the user.
- `require-tmux` keeps common development servers in tmux.
- `post-edit-check` reports diagnostics from locally installed linters after edits.

Run the command for your harness from this checkout with Python 3 and `uv` on PATH. Keep the checkout in place and restart the harness. The installer creates a Python 3.13 environment with `bashlex` under the target configuration directory. Branch checks need Git and an authenticated `gh`.

| Harness | Install |
|---|---|
| Claude Code | `python3 harness/install.py claude` |
| Pi | `python3 harness/install.py pi` |
| Alma | `python3 harness/install.py alma` |
| dsh | `python3 harness/install.py dsh` |

Append `--uninstall` to remove the hooks. Use `--config-dir DIR` for a different profile root on both commands. Alma logs the deny reason and shows the agent a generic cancellation. The dsh desktop and headless profiles need `@deepseek-ai/dsh-hooks-claude-code` installed.

## Tests

`tests/devflow/` holds the end-to-end tests for `devflow`. The tests use real git repositories, the `age` binaries, and the editor server over HTTP, so they need git 2.31 or later, Python 3.10 or later, `age` and `rsync` 3.1 or later on `PATH`:

```bash
python3 -m unittest discover -s tests/devflow
```

## License

The [MIT license](LICENSE) applies except in [`agents/`](agents/), which uses the [Apache License 2.0](agents/LICENSE).
