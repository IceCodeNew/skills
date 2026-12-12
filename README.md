# skills

Personal skills for LLM agents. One directory holds one skill, and the `SKILL.md` in that directory is the entry point.

## Skills

| Directory | What it does |
|---|---|
| `axiomatic-design-audit/` | Audits a codebase with MIT axiomatic design: extracts functional requirements, maps each one to a design parameter, builds the design matrix, and classifies the design as uncoupled, decoupled, or coupled. |
| `code-review-page/` | Extends the `review-walkthrough` skill for pull request review: one HTML walkthrough per pull request, including stacked ones, with findings that export as English pull request comments. Runs the review skills that match each changed file's language and kind in two phases, installing missing ones from their upstream, ablates unneeded abstractions, and adds measured complexity hotspots and maintainability findings. Talks to the user in Chinese on a Chinese page interface. Requires `review-walkthrough` to be installed. |
| `testing-discipline/` | Guides development with tests from the first line of business code: an intent test for each requirement, written before the code that meets it, and any other test only when it guards against a credible regression, never solely to raise coverage. Covers seams, expected values, the red-green loop, and real dependencies in place of mocks. |

## System prompt

[`system-prompt.md`](system-prompt.md) holds the global rules every session starts with, written in Chinese: architecture and interfaces, comments, tests, commits, deliverables, and language and writing. A project's explicit requirements, such as its AGENTS.md, CI, and lint configuration, override these rules. Where a skill's instructions conflict with these rules, these rules win.

## Use a skill

Copy or link the skill's directory into the skills folder of your agent. The agent reads `SKILL.md` at the start of a session and applies the skill when a task matches its `description` or the trigger phrases in its `when_to_use`.

## License

MIT. See [LICENSE](LICENSE).
