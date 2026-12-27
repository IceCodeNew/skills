# Review profile (fast pass)

Load only in review alongside [`fast.md`](fast.md) and matched `../languages/<lang>.md`.

## Targets

- **Local/PR**: diff local branches from merge base (full SHAs); for PRs, fetch GitHub base/head without switching branches and inspect at the verified head.
- **Stacks & parallel PRs**: verify ancestry, review each layer against its base, report divergence, and test parallel PR integration in a disposable worktree without resolving conflicts (attributing interactions to the responsible PR).
- **Freshness**: recheck base/head before delivery; if moved, recapture and re-review without mixing revisions.

## Scope, boundaries, and risk checks

Scale depth to blast radius and reversibility; skip ceremony for private, local, reversible edits:
- **Risk depth**: trace callers, consumers, and failures beyond diff for auth/perms/secrets, feature-gate leaks, local devex regressions, payments, data loss, schemas/migrations, public contracts, concurrency, prod config, deps, or destructive actions.
- **Diff scope**: flag lines outside task scope (bundled pure perf + behavior, speculative config/deps, unrelated churn, newly orphaned code); leave pre-existing dead code alone.
- **Contracts & boundaries**: exports/fields/flags/schemas/observables are compatibility contracts — flag unversioned breaks lacking migration/recovery and silent input widening (hides caller bugs). Flag seam bypasses, domain logic in shared layers, split authority/writers, and direct edits to generated files.
- **Recovery & suppressions**: verify persistence/async/I/O/irreversible paths handle partial/stale state, cancel/timeout, idempotency, conflict, uncertain commit, retry/restart/replay, converging to rollback, forward repair, or reconciliation. Baselines are shrink-only; flag new suppressions/weakened assertions/guard escapes unless the source is immutable and records why, owner, removal condition, and risk.

## Fast pass

1. Apply fast skills, `fast.md` self-checks, matched language review checks, and risk checks above; give next-change cost for maintainability findings.
2. Sketch a direct replacement for each new/extended abstraction from actual callers/contracts; recommend removal only if simpler code preserves behavior.
3. Measure changed functions statically at merge base and head (output outside checkout); report complexity/LOC deltas, additions, dropped helper splits, and missing data.
4. Verify findings against code/structs; grade `high`/`medium`/`low` by impact independent of confidence; merge only same-cause/same-fix duplicates. Anchor `file:line:side` with trigger, consequence, and fix. Check PR comments/bots only after independent review (avoiding anchoring), verify missed suggestions against code, and attribute sources.
