# Phase 1

Branches: record full SHAs; diff from merge base with requested, PR or default base. Live PR: fetch both refs without switching if permitted, verify head, recheck both before delivery; disclose local-only scope. Pin fixed commits. Check stack ancestry/divergence per layer against its base. When allowed, integrate parallel PRs in disposable worktrees; attribute interactions. Named files: no delta.

Scale to impact/reversibility. Trace callers, consumers and failures for access, secrets, gates, dev tooling, money/data loss, migrations, public contracts, concurrency, production config, dependencies and destructive actions. Respect documented trust, callers and exclusions. Report missing boundaries or recurring workarounds once at design level.

Flag scope creep, mixed optimization/behavior, speculative config/deps, churn and new orphans only. Trace cross-service/platform results through UI/API, storage and next action. Check versioning/migration, silent widening, error-as-absence before writes, admission/seam bypasses, misplaced logic, competing writers, generated edits and recovery on partial failure/cancel/timeout/retry/idempotency/conflict/restart. Baselines only shrink. Reject guard escapes, weaker checks or new suppressions except for immutable sources with reason, owner, removal condition and residual risk.

## Code only

Apply fast and language checks. Enforce project rules (instructions, lint, formatter) per item; otherwise require module style for the target version/dialect. Cite violations. Add only compatible safety guidance.

Check names, dense expressions, long conditions, complexity, helper boundaries, redundant guards, parameter count, preserved rationale and one-line reasons near subtle invariants. Check resource bounds, sibling survival on item errors, default/feature-off parity, primitive reuse, heuristic errors on valid/short/reordered inputs, stubs, unset/empty/invalid/sentinel config, filter symmetry, truthful status, atomic writes, validated appends and flush/close errors.

Sketch simpler equivalents for new/extended abstractions from callers, values, ownership, errors and extensions. Check dynamic dispatch before removal; preserve behavior. Measure changed functions statically both sides: complexity/LOC deltas, split/merged totals, additions and gaps. Size alone proves nothing.

## Report

Verify code/types. Merge only identical causes and fixes. Grade impact independently of confidence: P1 high/P2 medium/P3 low. Give file:line:side (old for deletions; omit side outside Git), trigger, consequence, fix and next-change cost. Then verify and credit comments/bots; disclose prior exposure.

Include revisions, findings, deltas, skills/scope, checks run/skipped/missing (including Phase 2) and cleanup.
