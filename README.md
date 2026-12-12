# skills

Personal skills for LLM agents. One directory holds one skill, and the `SKILL.md` in that directory is the entry point.

## Skills

| Directory | What it does |
|---|---|
| `axiomatic-design-audit/` | Audits a codebase with MIT axiomatic design: extracts functional requirements, maps each one to a design parameter, builds the design matrix, and classifies the design as uncoupled, decoupled, or coupled. |
| [`code-review-page/`](code-review-page/SKILL.md) | Extends [review-walkthrough](https://github.com/trailofbits/skills/tree/main/plugins/review-walkthrough/skills/review-walkthrough) with language-specific reviews, Chinese explanations and English findings. Uses the upstream HTML page and its PR comment export unchanged. |
| [`testing-discipline/`](testing-discipline/SKILL.md) | Guides test-first development with intent tests and real dependencies. After each design, implementation or refactoring step, try removing one abstraction at a time and check that the simpler version still meets the requirements. |

## System prompt

[`system-prompt.md`](system-prompt.md) holds the global rules every session starts with, written in Chinese: code generation and tests, architecture and interfaces, comments, commits, deliverables, and language and writing. A project's explicit requirements, such as its AGENTS.md, CI, and lint configuration, override these rules. Where a skill's instructions conflict with these rules, these rules win.

## Use a skill

Copy or link the skill's directory into the skills folder of your agent. The agent reads `SKILL.md` at the start of a session and applies the skill when a task matches its `description` or the trigger phrases in its `when_to_use`.

## License

MIT. See [LICENSE](LICENSE).
