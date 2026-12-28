# Fast profile

Load in development and review; upstream shorthand lives in [`../SKILL.md`](../SKILL.md).

- **Writing**: always load `writing-tech` (`eos`), plus `writing-en`, `writing-zh`, or `writing-ja` (`eos`) matching only the languages in the authored or reviewed text (keep report language rules separate from code language).
- **Docs and UX**: load `ux-writing` (`scarletkc/agents`) for user docs, messages, help, CLI, or UI, and `better-readme` (`tommy0103/better-readme-skill`) for READMEs.
- **Testing**: for code, tests, scripts, schemas, CI, build, or design work, load `testing-discipline` (`IceCodeNew/skills/tree/master/testing-discipline`) even when no test files changed. In review, anchor every missing intent or regression test to the affected behavior.
- **Entropy**: for production code, run `reclaim-code-entropy` (`Yevanchen/reclaim-code-entropy`) in `audit` mode during review or read-only design, and in `apply` mode during development only on touched or newly orphaned code.
- **Verification**: check external suggestions against actual code or docs before applying so wrong advice does not land, and keep titles, comments, and benchmarks synced after edits.
