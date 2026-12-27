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

In **development mode**, stop here after loading the matching fast skills and `../languages/<lang>.md` modules. Skip all review sections below.

## Review targets

- **Local branch**: diff from merge base using requested base, else open PR base or default branch (full SHAs).
- **PRs**: resolve GitHub base/head, fetch without switching branches, and inspect/measure at the verified PR head.
- **Stacks and parallel PRs**: verify stack ancestry, review each layer against its base, and report divergence. Check parallel PR integration in a disposable worktree without resolving conflicts; attribute interactions to the responsible PR and name the other.
- **Freshness**: recheck base/head before delivery; if either moved, recapture and re-review without mixing revisions.

## Scope, boundaries, and risk checks

Scale check depth to blast radius and reversibility; skip ceremony for private, local, reversible edits.

- **Risk-scaled depth**: trace callers, consumers, and failure paths beyond edited files for auth, permissions, secrets, feature-gate leaks, local devex regressions, payments, data loss, schemas/migrations, public/shared contracts, concurrency, prod config, deps, or destructive actions.
- **Diff scope**: flag lines not serving the task or required call-site, invariant, migration, recovery, or test updates (unrequested features, speculative config/deps, unrelated churn, newly orphaned code, or pure performance work bundled with unrelated behavior changes); leave pre-existing dead code alone.
- **Contracts**: exports, fields, flags, options, persisted schemas, and observables (error text, order, timing) are compatibility contracts. Flag unintended public growth, breaking changes lacking versioning/migration/cutover (consumer/data scope, retirement, recovery), and silent input widening or invented semantics (masks caller bugs and freezes accidental behavior).
- **Boundaries**: flag internal cross-module imports bypassing declared surfaces/seams, domain semantics pushed into shared layers for incidental reuse, parallel authority roots, admission bypasses, uncoordinated writers for one fact, and direct edits to generated/derived files.
- **Recovery**: for persistence, async/concurrency, external I/O, or irreversible/compensable effects, check partial/stale state, cancellation, timeout, idempotency, conflict, uncertain commit, retry, restart, and replay; flag recovery not converging to rollback, forward repair, or reconciliation.
- **Suppressions**: exception baselines are shrink-only because silencing checks hides regressions. Flag new lint/type/test suppressions, weakened assertions, skipped checks, broadened baselines, or guard escapes unless the source is immutable here and records why, owner, removal condition, and residual risk.

## Fast pass

1. Apply matching fast skills, matched `../languages/<lang>.md` review checks, and the checks above to the diff and surrounding code; state the next-change cost for maintainability findings.
2. For each new or extended abstraction, sketch a direct replacement by tracing actual callers, values, implementations, and contracts at the captured head (behavior, ownership, errors, extension points); recommend removal only if simpler code preserves required behavior, showing evidence or open verification items.
3. Measure changed functions at merge base and head with non-executing static tools (raw output outside checkout); report function, path, complexity, source lines, and deltas, marking additions, squash or refactor regressions that drop helper splits, and missing data (a large number alone is not a finding).
4. Verify findings against code (including actual struct and contract definitions); grade `high`/`medium`/`low` by impact independently of confidence; merge only duplicate causes with the same fix and keep distinct same-line issues separate. Anchor each (`file`, `line`, `side` — old side for deletions) with trigger, consequence, and fix. For PRs, check PR discussion and bot comments only after independent review (to avoid anchoring), verify any missed external suggestions against code semantics before citing them, and attribute their source.
