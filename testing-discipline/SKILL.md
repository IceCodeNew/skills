---
name: testing-discipline
description: "Guides intent, regression, differential oracle, and mutant-verified testing with real dependencies, evaluation hygiene, and single-variable ablation to remove unnecessary abstractions. Use whenever designing, implementing, refactoring, or fixing code, writing or reviewing tests, replacing mocks, or running benchmarks and evals. Not for root-cause debugging alone or full PR reviews (use i-see-n)."
when_to_use: "写业务代码, 写测试, 补测试, 评审测试, 意图测试, 回归测试, 不用 mock, 消融实验, 重构代码, write tests, review tests, intent test, regression test, replace mocks, ablation, oracle test, mutant"
dispatch_intent: "Testing with real dependencies, oracle/mutant verification, evaluation hygiene, and single-variable ablation"
---

# Testing and ablation

Use requirements to decide both what to test and which abstractions earn their keep; intent tests pin user-visible behavior so simplifications stay safe.

## Single-variable ablation

After each design, implementation, or refactor step, hold requirements and assertions fixed: (1) run baseline tests; (2) remove or inline one abstraction (group two only when removing one leaves an invalid state, e.g. private format writer + reader, stating the assumption); (3) re-run the same tests — keep the simpler version if everything holds, else revert and re-verify before the next step.

## Test types and seams

- **Intent tests**: once a vertical slice settles, add minimal black-box E2E scenarios for main + critical failure paths. Derive expectations from requirements or known literals rather than code (avoids encoding bugs); one logical assertion per test, changed only when requirements change.
- **Regression tests**: derive the contract from callers, test at the public boundary, confirm failure on unfixed code for the reported reason, then verify the fix.
- **Differential oracle tests**: for equivalent algorithm rewrites or hot-path optimizations, compare against a simple unoptimized oracle across edge alphabets (control bytes, encodings, mixed case), extreme limits (`-1`, `0`, caps, type max), and fast/slow fallbacks (e.g. stack-to-heap).
- **Necessity & seams**: add other tests only with a stated contract, credible regression, and gap in existing proof. Test once at the strongest public seam (integration > high fan-in > leaf), note what it misses, and avoid coverage padding.

## Verification, real dependencies, and eval hygiene

- **Mutant kills & non-vacuous fixtures**: pair negative assertions with a failing case; flip each new guard, threshold (±1), and tie-break comparator (in opposite input orders) one at a time to confirm tests fail. Before asserting a guard blocked an effect, verify the fixture triggers without the guard (e.g. positive base score, not zero) and produces the exact target input shape (e.g. pure zero-add deletion hunk), isolating masking paths.
- **Isolation & contracts**: isolate tests from host global/system configs (e.g. global Git config/ignore, inherited env vars) while keeping repo-local settings; pin only contracted behavior, not incidental tie-breaks. Check branch coverage only after these hold; move mechanical rules to lint/CI.
- **Real dependencies**: avoid mocks/fakes (they omit real constraints and skip client code). Run real local services/emulators with injected URLs; for remote APIs, use sandboxes or replay recorded responses at the network boundary (hand-writing only protocol faults). Inject time or use runtime fake clocks (`testing/synctest`, fake timers) instead of sleeping.
- **Eval hygiene**: separate tuning (dev) sets from held-out sets and label dev figures explicitly; resample hierarchically (groups + items) for cross-group CIs; report paired latency for all queries, affected subsets, and feature-off parity; flush long runs to `.partial` and publish atomically with no-overwrite protection, skipping known non-fatal boundary records with a count.
- **Reject anti-patterns**: internal coupling/mocks, circular expectations, false positives (skipped/empty checks), vacuous negative fixtures, source-text grepping as behavior proof, and fabricated persistence fixtures.
