# Fast profile

Loaded in both development and review. Upstream shorthand (`eos`, `psiace`, `tob`, and bare `owner/repo`) is defined in [`../SKILL.md`](../SKILL.md).

## Fast suite

Load matching skills below plus any matching `../languages/<lang>.md` modules:

- **Always**: `writing-tech` (tech text), `writing-en` (English text/findings), `writing-zh` (Chinese text/explanations) — `eos`.
- **Docs & i18n**: `writing-ja` (Japanese; `eos`); `ux-writing` (user docs/messages/help/CLI/UI; `scarletkc/agents`); `better-readme` (README; `tommy0103/better-readme-skill`).
- **Code** (source, tests, scripts, schemas, CI/build config, or code design):
  - `testing-discipline` (`IceCodeNew/skills/tree/master/testing-discipline`): in development for design, coding, refactoring, and tests; in review even with no test changes (intent tests for settled requirements covering main and critical failure paths, regression tests for fixes not test-first, changed tests, anchor gaps to affected behavior).
  - `reclaim-code-entropy` (`Yevanchen/reclaim-code-entropy`): production code — `audit` mode in review or read-only refactor design; `apply` mode in development only when refactoring touched or newly orphaned code, skip otherwise.

## Universal self-checks

Apply these language-neutral checks in both development and review:

- **Bounds and pushdown**: push filters to the data source before reading (pathspec, subtree, or query predicate), and enforce hard byte and item caps at stream chunk boundaries. Skip unlocatable noise at minimum granularity instead of discarding the containing unit. Pass an incumbent upper bound into fallback or tie-break searches to prevent quadratic blowups on colliding or repeated inputs.
- **Shared hot paths and reuse**: reuse existing repository primitives before writing local helpers. When touching infrastructure shared with existing paths, measure the baseline with the new feature off to confirm zero latency or memory regression.
- **Heuristics and self-contained contracts**: test fuzzy or reorder heuristics against semantic inverses (`a_to_b` vs `b_to_a`), already-valid tokens, and short low-signal inputs, especially on write or destructive refusals. Return complete, self-contained values across boundaries without deferred placeholder fields or borrowed views. Treat unset, empty (`VAR=`), and explicit off values for boolean toggles identically as silent off, warning only on invalid non-empty values.
- **Config, I/O, and guard symmetry**: prefer authoritative tool entry points over hand-rolled config parsers that miss layered scopes, includes, or environment overrides. Before appending to an existing file, verify regular-file type (rejecting blocking FIFOs or pipes) and schema or header compatibility, then check flush and close errors. Apply exclusion filters and override flags symmetrically across all paths (file, symbol, and graph or neighbor expansion), and keep status notes accurate to the branch that fired.
- **Verified feedback and synced artifacts**: verify every external human or bot suggestion against actual data structures and contracts before applying it. When code or measurements change, update titles, comments, and benchmark tables together so numbers and edge behavior stay aligned.
