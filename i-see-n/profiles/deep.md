Phase 2: read-only audits in scope. Add language deep checks and matching tob skills:

- sharp-edges: public APIs/config/auth/crypto
- differential-review: untrusted input/authn/authz/secrets
- supply-chain-risk-auditor: manifests/locks
- agentic-actions-auditor: AI GitHub Actions

Lead centrally; delegate independent checks within limits. Verify P1/P2 simplifications.

Dynamic ablation needs file/Git write grants plus either execution approval for this SHA or isolation from secrets/network/outside writes. Else stay read-only; label it static. If allowed, use then remove a disposable head worktree (not isolation). Compare cached baseline vs one abstraction removed; probe green results. Separately flip one guard; require targeted failure. Record both. Broken baseline/missing deps: inconclusive.

Reconcile passes; retract errors. Use Phase 1 report fields.
