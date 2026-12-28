# Deep profile

Load only in review after [`review.md`](review.md).

## Deep suite

Load matching `tob` skills plus language deep skills:

- `sharp-edges` (public APIs, config schemas, auth/crypto)
- `differential-review` (untrusted input, auth/authz, secrets)
- `supply-chain-risk-auditor` (manifests, lockfiles)
- `agentic-actions-auditor` (AI-agent GitHub Actions)

Keep language orchestrators in the main thread; delegate only independent checks a child's tools can finish within concurrency limits.

## Deep pass and ablation

1. Run matching deep audits read-only within the target's documented threat model and non-goals, and verify medium/high simplifications. When an audit reveals a missing or under-scoped boundary, raise one architectural finding on the boundary instead of listing out-of-scope bypasses.
2. Check file-write, Git-metadata, and execution permissions before creating any directory or worktree. When strictly read-only — or when execution is neither authorized at that revision nor sandboxed against credentials, network, and outside writes — keep ablation static and label it static.
3. When worktrees and execution are permitted, run ablations in a disposable worktree at the captured head (worktrees do not isolate permissions), then delete the worktree:
   - **Structural ablation**: run the narrowest cached check before and after removing one abstraction; if tests still pass, check for proof gaps before keeping.
   - **Behavioral mutation**: flip one guard and confirm the targeted assertion fails. Record both outcomes (a failing baseline or missing dependency is inconclusive).
4. Reconcile fast and deep passes, withdrawing disproved findings, and report using the chat review fields in [`review.md`](review.md).
