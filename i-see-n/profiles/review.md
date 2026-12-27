# Review profile (fast pass)

Load only in review mode alongside [`fast.md`](fast.md) and matched `../languages/<lang>.md` modules. Never load during development.

## Targets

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

1. Apply matching fast skills, `fast.md` universal self-checks, matched `../languages/<lang>.md` review checks, and the checks above to the diff and surrounding code; state the next-change cost for maintainability findings.
2. For each new or extended abstraction, sketch a direct replacement by tracing actual callers, values, implementations, and contracts at the captured head (behavior, ownership, errors, extension points); recommend removal only if simpler code preserves required behavior, showing evidence or open verification items.
3. Measure changed functions at merge base and head with non-executing static tools (raw output outside checkout); report function, path, complexity, source lines, and deltas, marking additions, squash or refactor regressions that drop helper splits, and missing data (a large number alone is not a finding).
4. Verify findings against code (including actual struct and contract definitions); grade `high`/`medium`/`low` by impact independently of confidence; merge only duplicate causes with the same fix and keep distinct same-line issues separate. Anchor each (`file`, `line`, `side` — old side for deletions) with trigger, consequence, and fix. For PRs, check PR discussion and bot comments only after independent review (to avoid anchoring), verify any missed external suggestions against code semantics before citing them, and attribute their source.
