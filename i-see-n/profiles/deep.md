# Deep profile

Load only in review after [`review.md`](review.md).

## Deep suite

Load matching `tob` skills plus language deep skills: `sharp-edges` (public APIs, config schemas, auth/crypto), `differential-review` (untrusted input, auth/authz, secrets), `supply-chain-risk-auditor` (manifests/lockfiles), `agentic-actions-auditor` (AI-agent GitHub Actions). Keep language orchestrators in the main thread; delegate only independent checks a child's tools can finish within concurrency limits.

## Deep pass and ablation

1. Run matching deep audits read-only (no builds, tests, or executable configs merely to review) scoped to the target's documented threat model and non-goals, and verify medium/high simplifications; when a deep audit reveals a missing or under-scoped boundary, raise one architectural finding on the boundary rather than enumerating out-of-scope bypasses.
2. Check file-write, Git-metadata, and execution permissions before creating any directory or worktree. In strictly read-only mode (or when execution is neither explicitly authorized at that revision nor sandboxed against credentials, network, and outside writes), skip worktree creation, keep ablation static, and label it static.
3. Only when worktree creation and execution are permitted, run ablations in a disposable worktree at the captured head (worktrees do not isolate permissions): run the narrowest check with cached dependencies before and after removing one abstraction (structural ablation — check proof gaps before keeping if tests pass) or flipping one guard (behavioral mutation — confirm the expected assertion fails), record both outcomes (failing baseline or missing dependency is inconclusive), and delete the worktree.
4. Reconcile fast and deep passes, withdrawing disproved findings. In chat reviews, report revision range, verified findings, complexity deltas, applied skills and scope, checks run or skipped, missing checks, and remaining cleanup.
