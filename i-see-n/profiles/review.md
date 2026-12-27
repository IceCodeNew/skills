# Review profile (fast pass)

Load only in review alongside [`fast.md`](fast.md), [`code.md`](code.md) (for code changes), and matched `../languages/<lang>.md`.

## Targets

- **Local branches**: diff from the merge base using the requested base, else the open PR base or default branch (record full SHAs).
- **PRs**: fetch GitHub base and head without switching branches, and inspect at the verified head.
- **Stacks and parallel PRs**: verify ancestry, review each layer against its base, and report divergence. Test parallel PR integration in a disposable worktree without resolving conflicts; attribute interactions to the responsible PR and name the other PR.
- **Freshness**: recheck base and head before delivery. If either moved, recapture and re-review without mixing revisions.

## Scope, boundaries, and risk checks

Scale depth to blast radius and reversibility; skip ceremony for private, local, reversible edits:

- **Risk depth**: trace callers, consumers, and failure paths beyond the diff for auth, permissions, secrets, feature-gate leaks, local devex regressions, payments, data loss, schemas or migrations, public contracts, concurrency, production config, dependencies, or destructive actions.
- **Diff scope**: flag lines that do not serve the task or required call-site, invariant, migration, recovery, or test updates (such as unrequested features, bundled pure performance plus behavior changes, speculative config or dependencies, unrelated churn, or newly orphaned code). Leave pre-existing dead code alone.
- **Contracts and boundaries**: exports, fields, flags, schemas, and observables are compatibility contracts. Flag unversioned breaks lacking migration or recovery, unintended public growth, silent input widening, invented semantics, and admission bypasses, because they hide caller bugs. Flag seam bypasses, domain logic in shared layers, split authority or writers, and direct edits to generated files.
- **Recovery and suppressions**: verify persistence, async, I/O, and irreversible paths handle partial or stale state, cancellation, timeouts, idempotency, conflicts, uncertain commits, and retry, restart, or replay, converging to rollback, forward repair, or reconciliation. Baselines are shrink-only because silencing checks hides regressions; flag new suppressions, weakened assertions, or guard escapes unless the source is immutable and records the reason, owner, removal condition, and residual risk.

## Code verification checklist

Verify that the implementation upheld every item below (skip for docs-only diffs):

- **Readability and structure**: check for cryptic abbreviations, crammed one-liners or ~200-char boolean conditions, wide parameter lists or multi-out-param signatures that belong in a small struct/record, high-complexity functions or dropped helper splits (especially after refactors or squashes), redundant inner defensive checks already proved by outer invariants, and language- or format-specific heuristics buried in generic logic.
- **Comments and alignment**: check that existing load-bearing comments (including comments extracted by doc generators) survived, non-obvious invariants carry a one-line why-comment beside the code they govern, comments match actual edge behavior, and titles, docs, and benchmarks agree with the code.
- **Bounds, pushdown, and hot paths**: check that filters push down to the data source (pathspec, subtree, or predicate), stream reads cap bytes and items at chunk boundaries, unlocatable noise skips per item rather than dropping the containing unit, fallback searches pass an incumbent upper bound, repo primitives are reused, and shared hot-path edits verify feature-off parity.
- **Heuristics, contracts, and I/O**: check fuzzy or reorder rules against semantic inverses, already-valid tokens, and short low-signal inputs (especially on write refusals); verify complete return values (no placeholders or borrowed views), silent-off handling for unset/`VAR=`/explicit-off toggles (warning only on invalid non-empty values), authoritative CLI/library entry points over partial parsers, regular-file (non-FIFO) and header/schema checks plus flush/close checks before append, symmetric exclusion/override filters across paths, and status messages matching the branch actually taken.

## Fast pass

1. Apply fast skills, matched language review checks, and the risk and verification checklists above. State the next-change cost for maintainability findings.
2. Sketch a direct replacement for each new or extended abstraction from actual callers, values, implementations, ownership, errors, and extension points at the captured head. Recommend removal only if simpler code preserves behavior, showing evidence or open verification items.
3. Measure changed functions statically at merge base and head (write output outside the checkout). Report complexity and LOC deltas, additions, dropped helper splits, and missing data (a large number alone is not a finding).
4. Verify findings against code and structs, grade `high`, `medium`, or `low` by impact independent of confidence, merge only same-cause/same-fix duplicates, and keep distinct same-line issues separate. Anchor each finding with `file:line:side` (`old` side for deletions), trigger, consequence, and fix. Check PR comments and bot reviews only after independent review to avoid anchoring; verify missed suggestions against code and attribute sources.
