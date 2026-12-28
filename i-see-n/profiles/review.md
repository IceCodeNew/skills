# Review profile (fast pass)

Load only in review alongside [`fast.md`](fast.md) and matched `../languages/<lang>.md`.

## Targets and freshness

- **Local branches**: diff from merge base against the requested base, open PR base, or default branch, recording full SHAs.
- **PRs and fixed commits**: for live PR reviews, fetch base and head without switching branches and inspect the verified head (skip fetching when strictly read-only and state local coverage).
  - Recheck base and head before delivery so revisions never mix; for fixed-commit audits, stay on the specified revision.
- **Stacks and parallel PRs**: verify ancestry, review each layer against its base, and note divergence. Test parallel PR integration in a disposable worktree when permitted, attributing interactions to the responsible PR.
- **Standalone files**: treat the named files as the scope, anchor findings as `file:line`, and skip merge-base deltas.

## Risk and boundary checks

Scale depth to blast radius and reversibility; skip ceremony for private, local, reversible edits:

- **Risk depth**: trace callers, consumers, and failure paths beyond the diff for auth, permissions, secrets, feature-gate leaks, local devex regressions, payments, data loss, schemas/migrations, public contracts, concurrency, production config, dependencies, or destructive actions.
- **Threat model and non-goals**: check documented trust boundaries, intended callers, and non-goals before grading bypass findings, evaluating controls within that boundary.
  - When a control is mis-scoped or accumulates non-converging workarounds, raise one architectural finding on the boundary or design instead of listing out-of-scope edge cases.
- **Diff scope**: flag unrequested features, bundled performance-plus-behavior changes, speculative config/deps, unrelated churn, and newly orphaned code. Leave pre-existing dead code alone.
- **Contracts and state layers**: trace cross-service or cross-platform flows across return value, UI/API state, persisted state, and next operation.
  - Flag unversioned breaks without migration/recovery, silent input widening, state-collapsing fallbacks that hide error-vs-absence distinctions (especially before writes), and admission bypasses.
- **Boundaries and recovery**: flag seam bypasses, domain logic pushed into shared layers, split writers, direct edits to generated files, and missing convergence (rollback, forward repair, or reconciliation) on partial failure, cancellation, timeout, idempotency, conflict, or restart.
- **Suppressions**: baselines shrink only because silencing checks hides regressions. Flag new suppressions, weakened assertions, or guard escapes unless the source is immutable and the suppression states reason, owner, removal condition, and residual risk.

## Code verification checklist

Apply to code diffs (skip on docs-only diffs):

- **Readability and structure**: flag cryptic abbreviations, crammed one-liners, overly long conditions, high-complexity functions, refactors that collapse clear helper boundaries, redundant checks already proved by outer invariants, and overly wide parameter lists.
- **Comments and docs**: check that design-rationale comments survived accurately, non-obvious invariants carry a nearby one-line why-comment, and comments, titles, docs, and benchmarks match actual edge behavior.
- **Bounds and hot paths**: verify explicit resource bounds on untrusted or large streams, loops, and searches; confirm recoverable per-item errors do not silently discard sibling data; verify default or feature-off parity on shared hot paths.
- **Reuse and heuristics**: confirm repo primitives are reused without merging unrelated domain logic, domain heuristics stay out of generic layers, and fuzzy/heuristic rules do not misfire on valid, short, or reordered inputs.
- **Contracts, config, and I/O**: flag placeholder return stubs, inconsistent config edge semantics (unset, empty, invalid, sentinels), asymmetric filters across paths, and status messages that disagree with the branch taken.
  - Check persisted writes for torn-update protection, validated appends, and checked flush/close errors where durability matters.

## Fast pass procedure

1. Apply fast skills, matched language checks, and the checklists above. State the next-change cost for maintainability findings.
2. Sketch a direct replacement for each new or extended abstraction from real callers, values, ownership, errors, and extension points. Check dynamic dispatch (traits, macros, callbacks, generated code) before flagging dead code, and recommend removal only when simpler code preserves behavior.
3. Measure changed functions statically at merge base and head (in memory when strictly read-only). Report complexity and LOC deltas (including combined totals when helpers split or merge), additions, and missing data; a large number alone is not a finding.
4. Verify every finding against real code and types, grade `high` (P1), `medium` (P2), or `low` (P3) by impact independent of confidence, and merge only same-cause/same-fix duplicates.
5. Anchor each finding with `file:line:side` (`old` for deletions; `file:line` outside Git), trigger, consequence, and fix. Check PR comments and bot reviews only after independent review (or disclose prior context), verifying missed suggestions against code and attributing sources.
6. When stopping after Phase 1 in chat, report revision range, verified findings, complexity deltas, applied skills and scope, checks run or skipped (including skipped Phase 2), missing checks, and remaining cleanup.
