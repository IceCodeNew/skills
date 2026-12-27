# Fast profile

Load in development and review; upstream shorthand lives in [`../SKILL.md`](../SKILL.md). For code, tests, scripts, schemas, CI/build, or design changes, also load [`code.md`](code.md) and matched `../languages/<lang>.md` (skip both on docs-only edits).

## Fast suite

- **Always**: `writing-tech`, `writing-en`, `writing-zh` (`eos`).
- **Docs & i18n**: `writing-ja` (`eos`); `ux-writing` (user docs, messages, help, CLI, UI; `scarletkc/agents`); `better-readme` (README; `tommy0103/better-readme-skill`).
- **Code** (source, tests, scripts, schemas, CI/build, design): `testing-discipline` (`IceCodeNew/skills/tree/master/testing-discipline`; dev + review even without test edits — in review, check intent tests for settled requirements covering main + critical failure paths, regression tests for fixes not test-first, changed tests, and anchor gaps to affected behavior); `reclaim-code-entropy` (`Yevanchen/reclaim-code-entropy`; production code — `audit` in review/read-only design, `apply` in dev only when refactoring touched/newly orphaned code, skip otherwise).
- **Verification & sync**: verify external suggestions against actual code or docs before applying so wrong advice does not land; keep titles, comments, and benchmarks aligned after edits.
