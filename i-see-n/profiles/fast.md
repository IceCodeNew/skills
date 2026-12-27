# Fast profile

Load in development and review; upstream shorthand lives in [`../SKILL.md`](../SKILL.md).

## Fast suite

Load matching skills below plus matched `../languages/<lang>.md`:
- **Always**: `writing-tech`, `writing-en`, `writing-zh` (`eos`).
- **Docs & i18n**: `writing-ja` (`eos`); `ux-writing` (docs/CLI/UI; `scarletkc/agents`); `better-readme` (README; `tommy0103/better-readme-skill`).
- **Code** (source, tests, scripts, schemas, CI/build, design): `testing-discipline` (`IceCodeNew/skills/tree/master/testing-discipline`; dev + review even without test edits); `reclaim-code-entropy` (`Yevanchen/reclaim-code-entropy`; `audit` in review/read-only design, `apply` in dev only on touched/newly orphaned code).

## Universal self-checks

Apply in development and review to prevent recurring regressions:
- **Bounds & pushdown**: push filters to the data source (pathspec/subtree/predicate), cap stream bytes/items at chunk boundaries, skip unlocatable noise per item rather than dropping the containing unit, and pass an incumbent upper bound into fallback searches to prevent quadratic blowups.
- **Reuse & hot paths**: reuse existing repo primitives first; benchmark feature-off baselines when changing shared infrastructure to ensure zero latency/memory regression.
- **Heuristics & contracts**: test fuzzy/reorder rules against semantic inverses (`a_to_b` vs `b_to_a`), already-valid tokens, and short low-signal inputs (especially on write refusals). Return complete values without placeholders or borrowed views. Treat unset, empty (`VAR=`), and explicit off boolean toggles identically as silent off, warning only on invalid non-empty values.
- **Config, I/O & symmetry**: prefer authoritative CLI/library entry points over partial config parsers; before appending, check regular-file type (rejecting blocking FIFOs/pipes) and schema/header match, then check flush/close errors. Apply exclusion filters/overrides symmetrically across file/symbol/neighbor paths and match status messages to the actual branch.
- **Verified feedback & sync**: verify external suggestions against code before applying; keep titles, comments, and benchmarks aligned after edits.
