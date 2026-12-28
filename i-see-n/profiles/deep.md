Phase 2: audit in scope, read-only. Add language deep checks and matching tob skills:

- sharp-edges: public APIs/config/auth/crypto
- differential-review: untrusted input/authn/authz/secrets
- supply-chain-risk-auditor: manifests/locks
- agentic-actions-auditor: AI GitHub Actions

Lead centrally; delegate feasible independent checks within limits. Verify P1/P2 simplifications.

Static only (label it) in read-only mode. Otherwise require file/Git permissions plus exact-revision approval or sandboxing from secrets/network/outside writes. Use then remove disposable head worktree (not isolation). Compare narrow cached baseline vs one abstraction removed; probe green results for gaps. Flip one guard separately; expect failure. Record both outcomes. Broken baseline/missing deps: inconclusive.

Reconcile passes; retract errors. Use Phase 1 report fields.
