Phase 2: read-only. For code consult [standards](../references/standards.md). Add language deep checks and matched tob skills:

- sharp-edges: public APIs/config/auth/crypto
- differential-review: untrusted input/authn/authz/secrets
- supply-chain-risk-auditor: manifests/locks
- agentic-actions-auditor: AI GitHub Actions

Lead; delegate independent checks within limits. Verify P1/P2 simplifications.

Dynamic ablation requires file/Git write grants plus either SHA execution approval or isolation from secrets/network/outside writes. Else stay read-only; label static. If allowed use then remove a disposable head worktree (not isolation). Remove one abstraction vs cached baseline; probe passes. Separately flip one guard; require targeted failure. Record both. Broken baseline/missing deps: inconclusive.

Reconcile; retract errors. Use Phase 1 report fields.
