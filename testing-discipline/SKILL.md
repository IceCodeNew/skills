---
name: testing-discipline
description: "Guides intent, regression, differential oracle, and mutant-verified testing with real dependencies, evaluation hygiene, and single-variable ablation to remove unnecessary abstractions. Use whenever designing, implementing, refactoring, or fixing code, writing or reviewing tests, replacing mocks, or running benchmarks and evals. Not for root-cause debugging alone or full PR reviews (use i-see-n)."
when_to_use: "写业务代码, 写测试, 补测试, 评审测试, 意图测试, 回归测试, 不用 mock, 消融实验, 重构代码, write tests, review tests, intent test, regression test, replace mocks, ablation, oracle test, mutant"
dispatch_intent: "Testing with real dependencies, oracle/mutant verification, evaluation hygiene, and single-variable ablation"
---

# Testing and ablation

Use requirements to decide what to test and which abstractions earn their keep; intent tests pin user-visible behavior so simplifications stay safe.

## Single-variable ablation

After each design, implementation, or refactor step, hold requirements and assertions fixed: (1) run baseline tests; (2) remove or inline one abstraction (pair two only when removing one is invalid, e.g. private format writer + reader, stating why); (3) re-run the same tests — keep the simpler version if everything holds, else revert and re-verify before the next step.

## Test types and seams

- **Intent**: once a vertical slice settles, add minimal black-box E2E scenarios for main + critical failure paths. Derive expectations from requirements/literals rather than code (avoids encoding bugs); one logical assertion per test, changed only when requirements change.
- **Regression**: derive contract from callers, test at the public boundary, confirm failure on unfixed code for the reported reason, then verify the fix.
- **Differential oracle**: for equivalent algorithm rewrites or hot-path optimizations, compare against a simple unoptimized oracle across edge alphabets (control bytes, encodings, mixed case), extreme limits (`-1`, `0`, caps, type max), and stack/heap fallbacks.
- **Necessity & seams**: add tests only with a stated contract, credible regression, and proof gap. Test once at the strongest public seam (integration > high fan-in > leaf), note what it misses, and avoid coverage padding.

## Verification, real dependencies, and eval hygiene

- **Mutant kills & non-vacuous fixtures**: pair negative assertions with a failing case; flip each new guard, threshold (±1), and tie-break comparator (opposite input orders) one at a time to prove tests fail. Before asserting a guard blocked an effect, confirm the fixture triggers without it (e.g. positive base score, exact target hunk shape) with masking paths isolated.
- **Isolation & contracts**: isolate tests from host global/system configs while keeping repo-local settings; pin only contracted behavior, not incidental tie-breaks. Check branch coverage only after these hold; move mechanical rules to lint/CI.
- **Real dependencies**: avoid mocks/fakes (they hide real constraints and skip client code). Use real local services/emulators with injected URLs; for remote APIs, use sandboxes or replay recorded responses at the network boundary (hand-writing only protocol faults). Inject time or fake clocks (`testing/synctest`, fake timers) instead of sleeping.
- **Eval hygiene**: separate dev tuning sets from held-out sets and label dev metrics; resample hierarchically (groups + items) for cross-group CIs; report paired latency across all queries, affected subsets, and feature-off parity; flush long runs to `.partial` and publish atomically without overwriting, counting skipped non-fatal boundary records.
- **Reject**: internal coupling/mocks, circular expectations, false-positive skips, vacuous negative fixtures, source-text grepping as behavior proof, and fabricated persistence fixtures.
