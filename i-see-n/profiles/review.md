# Review profile (fast pass)

Load only in review alongside [`fast.md`](fast.md) and, for code changes, matched `../languages/<lang>.md` (skip `code.md` and skip `languages/*.md` on docs-only diffs).

## Targets

- **Local branches**: diff from the merge base using the requested base, else the open PR base or default branch (record full SHAs).
- **PRs and fixed commits**: for live PR reviews, fetch GitHub base and head without switching branches and inspect at the verified head (skip fetching when strictly read-only and report local revision coverage). For fixed-commit audits, stay on the specified revision without chasing remote head.
- **Stacks and parallel PRs**: verify ancestry, review each layer against its base, and report divergence. Test parallel PR integration in a disposable worktree without resolving conflicts when worktrees are permitted; attribute interactions to the responsible PR and name the other PR.
- **Standalone files outside Git**: treat the named files as the review scope, anchor findings as `file:line`, and skip merge-base deltas.
- **Freshness**: on live PR reviews with remote access permitted, recheck base and head before delivery; if either moved, recapture and re-review without mixing revisions.

## Scope, boundaries, and risk checks

Scale depth to blast radius and reversibility; skip ceremony for private, local, reversible edits:

- **Risk depth**: trace callers, consumers, and failure paths beyond the diff for auth, permissions, secrets, feature-gate leaks, local devex regressions, payments, data loss, schemas or migrations, public contracts, concurrency, production config, dependencies, or destructive actions.
- **Threat model and non-goals**: verify documented trust boundaries, intended callers, and explicit non-goals before grading bypass or hardening findings. Evaluate controls within that stated boundary; when a control is mis-scoped or accumulates recurring workarounds without converging, raise one architectural finding on the boundary or design instead of enumerating out-of-scope edge cases.
- **Diff scope**: flag lines outside the task or required call-site, invariant, migration, recovery, or test updates (such as unrequested features, bundled pure performance plus behavior changes, speculative config or dependencies, unrelated churn, or newly orphaned code). Leave pre-existing dead code alone.
- **Contracts**: exports, fields, flags, schemas, and observables are compatibility contracts. Trace multi-service or cross-platform requests end to end (caller → route → each backend → success, failure, and partial responses → client state) and verify all four state layers (return value, exposed UI/API state, persisted state, next operation). Flag unversioned breaks lacking migration or recovery, unintended public growth, silent input widening, state-collapsing mappings that lose error-vs-absence distinctions (especially when fallbacks trigger writes), invented semantics, and admission bypasses.
- **Module boundaries**: flag seam bypasses, domain logic in shared layers, split authority or writers, and direct edits to generated files.
- **Recovery**: verify persistence, async, I/O, and irreversible paths handle partial or stale state, cancellation, timeouts, idempotency, conflicts, uncertain commits, and retry, restart, or replay, converging to rollback, forward repair, or reconciliation.
- **Suppressions**: baselines are shrink-only because silencing checks hides regressions. Flag new suppressions, weakened assertions, or guard escapes unless the source is immutable and the suppression records the reason, owner, removal condition, and residual risk.

## Code verification checklist

Verify applicable items on code diffs (skip for docs-only diffs):

- **Readability**: flag cryptic abbreviations, crammed one-liners, and overly long boolean conditions.
- **Complexity and signatures**: flag high-complexity functions, refactors that collapse clear helper or module boundaries into tangled code, redundant inner checks already proved by outer invariants with no intervening suspension, external call, or shared-state mutation, and overly wide or multi-out-param signatures.
- **Heuristics and comments**: flag language- or format-specific heuristics buried in generic logic. Check that existing design-rationale comments survived accurately, non-obvious invariants carry a nearby one-line why-comment, and comments, titles, docs, and benchmarks match actual edge behavior.
- **Bounds and failure granularity**: check that untrusted or large streams, loops, and searches enforce explicit resource bounds without avoidable upstream work, and that recoverable per-item errors do not silently discard valid sibling data.
- **Reuse and hot paths**: check that repository primitives are reused instead of duplicated, without merging unrelated business modules that happen to look similar; verify default or feature-off parity on shared hot-path edits.
- **Heuristic edge cases**: check fuzzy matching or heuristic rules for false positives on valid inputs, short or low-signal edge cases, and order-dependent instability.
- **Contracts and config semantics**: verify complete return values (no placeholder stubs) and check that configuration edge values (unset, empty, invalid, and documented sentinel values) follow consistent, explicit semantics without silent coercion.
- **I/O integrity and symmetry**: check that persisted writes protect against torn or partial updates, validate target format or preconditions when appending to existing files, and check flush or close errors where durability matters. Verify symmetric exclusion or override filters across paths, and match status or error messages to the branch actually taken.

## Fast pass

1. Apply fast skills, matched language review checks, and the risk and verification checklists above. State the next-change cost for maintainability findings.
2. Sketch a direct replacement for each new or extended abstraction from actual callers, values, implementations, ownership, errors, and extension points at the captured head. Verify dynamic dispatch (traits, macros, callbacks, generated code) manually before flagging dead code. Recommend removal only if simpler code preserves behavior, showing evidence or open verification items.
3. Measure changed functions statically at merge base and head (in memory when strictly read-only, else write output outside the checkout). Report complexity and LOC deltas for changed functions (including combined totals when helpers are split or merged), plus additions and missing data (a large number alone is not a finding).
4. Verify findings against code and structs, grade `high` (P1), `medium` (P2), or `low` (P3) by impact independent of confidence, merge only same-cause/same-fix duplicates, and keep distinct same-line issues separate. Anchor each finding with `file:line:side` (`old` side for deletions; `file:line` outside Git), trigger, consequence, and fix. Check PR comments and bot reviews only after independent review (or disclose prior context if already seen); verify missed suggestions against code and attribute sources. When stopping after Phase 1 in a chat review, report revision range, verified findings, complexity deltas, applied skills and scope, checks run or skipped (including skipped Phase 2 deep audits), missing checks, and remaining cleanup.
