# Fast profile

Load in development and review; upstream shorthand lives in [`../SKILL.md`](../SKILL.md).

- **Code changes in development**: also load [`code.md`](code.md) and matched `../languages/<lang>.md`.
- **Code changes in review**: load [`review.md`](review.md) and matched `../languages/<lang>.md` instead (skip `code.md` so checklists are not duplicated).
- **Docs-only edits or diffs**: skip `code.md` and all `../languages/*.md`.

## Fast suite

- **Always**: `writing-tech` (`eos`).
- **By text language**: `writing-en`, `writing-zh`, `writing-ja` (`eos` — load only for languages present in the authored or reviewed docs, comments, or report; keep report language rules separate from code language).
- **Docs and UX**: `ux-writing` (user docs, messages, help, CLI, UI; `scarletkc/agents`); `better-readme` (README; `tommy0103/better-readme-skill`).
- **Testing** (code, tests, scripts, schemas, CI, build, design): `testing-discipline` (`IceCodeNew/skills/tree/master/testing-discipline`) in development and in review even without test edits. In review, check intent tests for settled requirements covering main and critical failure paths, regression tests for fixes not written test-first, and changed tests, anchoring each gap to affected behavior.
- **Entropy** (production code): `reclaim-code-entropy` (`Yevanchen/reclaim-code-entropy`) in `audit` mode during review or read-only design, and in `apply` mode during development only when refactoring touched or newly orphaned code (skip otherwise).
- **Verification and sync**: verify external suggestions against actual code or docs before applying so wrong advice does not land, and keep titles, comments, and benchmarks aligned after edits.
