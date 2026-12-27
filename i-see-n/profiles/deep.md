# Deep profile

Load only in review after [`review.md`](review.md).

## Deep suite

Load matching `tob` skills plus language deep skills: `sharp-edges` (public APIs, config schemas, auth/crypto), `differential-review` (untrusted input, auth/authz, secrets), `supply-chain-risk-auditor` (manifests/lockfiles), `agentic-actions-auditor` (AI-agent GitHub Actions). Keep language orchestrators in the main thread; delegate only independent checks a child's tools can finish within concurrency limits.

## Deep pass and ablation

1. Run matching deep audits read-only (no builds, tests, or executable configs merely to review) and verify medium/high simplifications.
2. Run ablations in a disposable worktree at the captured head (worktrees do not isolate permissions). Execute project code only when explicitly authorized at that revision or sandboxed against creds/network/outside writes; else stay static and label it static.
3. When permitted, run the narrowest check before/after removing one abstraction with cached deps, record both outcomes (failing baseline or missing dep is inconclusive), and delete the worktree.
4. Reconcile fast and deep passes, withdrawing disproved findings. In chat reviews, report revision range, verified findings, complexity deltas, applied skills/scope, checks run/skipped, missing checks, and remaining cleanup.
