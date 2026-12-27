# Deep profile

Load only in review mode after [`review.md`](review.md) completes. Never load during development.

## Deep suite

Load matching skills below (all `tob`) plus any deep-tier skills declared in matched `../languages/<lang>.md` modules:

- `sharp-edges` — public APIs, config schemas, auth, or crypto.
- `differential-review` — untrusted input, auth/authz, or secrets.
- `supply-chain-risk-auditor` — dependency manifests or lockfiles.
- `agentic-actions-auditor` — GitHub Actions workflows running an AI agent.

Keep orchestrators named in language modules in the main thread; delegate only independent checks a child's tools can finish within concurrency limits.

## Deep pass and ablation

1. Run matching deep audits read-only (never build, run tests, or load executable config merely to review) and verify simplifications behind medium and high findings.
2. Run ablations in a disposable worktree at the captured head (a worktree does not isolate permissions). Execute project code only if the user explicitly authorized execution at that revision or the sandbox blocks credentials, network, and outside writes; otherwise stay static and label the check static.
3. When permitted, run the narrowest check before and after removing one abstraction using existing toolchains and cached dependencies, record both outcomes (a failing baseline or missing dependency is inconclusive), and delete the worktree.
4. Reconcile fast and deep passes, correcting or withdrawing disproved findings. In standalone chat reviews, report revision range, verified findings, complexity deltas, applied skills and scope, checks run or skipped, missing checks, and remaining cleanup.
