# skills

Personal skills for LLM agents. One directory holds one skill, and the `SKILL.md` in that directory is the entry point.

## Skills

| Directory | What it does |
|---|---|
| `axiomatic-design-audit/` | Audits a codebase with MIT axiomatic design: extracts functional requirements, maps each one to a design parameter, builds the design matrix, and classifies the design as uncoupled, decoupled, or coupled. |
| [`code-review-page/`](code-review-page/SKILL.md) | Extends [review-walkthrough](https://github.com/trailofbits/skills/tree/main/plugins/review-walkthrough/skills/review-walkthrough) with language-specific reviews, Chinese explanations and English findings. Uses the upstream HTML page and its PR comment export unchanged. |
| `testing-discipline/` | Guides development with tests from the first line of business code: an intent test for each requirement, written before the code that meets it, and any other test only when it guards against a credible regression, never solely to raise coverage. Covers seams, expected values, the red-green loop, and real dependencies in place of mocks. Also runs the ablation pass, which removes abstractions and design the requirements do not need. |

## System prompt

[`system-prompt.md`](system-prompt.md) holds the global rules every session starts with, written in Chinese: code generation and tests, architecture and interfaces, comments, commits, deliverables, and language and writing. A project's explicit requirements, such as its AGENTS.md, CI, and lint configuration, override these rules. Where a skill's instructions conflict with these rules, these rules win.

## Use a skill

Copy or link the skill's directory into the skills folder of your agent. The agent reads `SKILL.md` at the start of a session and applies the skill when a task matches its `description` or the trigger phrases in its `when_to_use`.

## License

MIT. See [LICENSE](LICENSE).
