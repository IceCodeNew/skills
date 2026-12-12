# skills

Personal skills for LLM agents. One directory holds one skill, and the `SKILL.md` in that directory is the entry point.

## Skills

| Directory | What it does |
|---|---|
| `axiomatic-design-audit/` | Audits a codebase with MIT axiomatic design: extracts functional requirements, maps each one to a design parameter, builds the design matrix, and classifies the design as uncoupled, decoupled, or coupled. |
| [`code-review-page/`](code-review-page/SKILL.md) | Extends [review-walkthrough](https://github.com/trailofbits/skills/tree/main/plugins/review-walkthrough/skills/review-walkthrough) with language-specific reviews, Chinese explanations and English findings. Uses the upstream HTML page and its PR comment export unchanged. |
| `devflow/` | Sets up the development workflow that every agent session in one git repository follows: stages from requirements to CI monitoring and merging, task types that pass through only the stages they need, where each failure returns, and plugin files per stage. The workflow lives on a local branch, encrypted with age, and a pre-push hook rejects any push of that branch. Users preview and edit it on an HTML and CSS page with no JavaScript. A short block in the repository's AGENTS.md, and in CLAUDE.md when the repository has one, tells new sessions to read it. |
| [`testing-discipline/`](testing-discipline/SKILL.md) | Guides test-first development with intent tests and real dependencies. After each design, implementation or refactoring step, try removing one abstraction at a time and check that the simpler version still meets the requirements. |

## System prompt

[`system-prompt.md`](system-prompt.md) holds the global rules every session starts with, written in Chinese: code generation and tests, architecture and interfaces, comments, commits, deliverables, and language and writing. A project's explicit requirements, such as its AGENTS.md, CI, and lint configuration, override these rules. Where a skill's instructions conflict with these rules, these rules win.

## Use a skill

Copy or link the skill's directory into the skills folder of your agent. The agent reads `SKILL.md` at the start of a session and applies the skill when a task matches its `description` or the trigger phrases in its `when_to_use`.

## Tests

`tests/devflow/` holds the end-to-end tests for `devflow`. The tests use real git repositories, the `age` binaries, and the editor server over HTTP, so they need git 2.31 or later, Python 3.10 or later, `age` and `rsync` 3.1 or later on `PATH`:

```bash
python3 -m unittest discover -s tests/devflow
```

## License

MIT. See [LICENSE](LICENSE).
