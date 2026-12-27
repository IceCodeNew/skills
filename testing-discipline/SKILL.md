---
name: testing-discipline
description: "Guides intent, regression, differential oracle, and mutant-verified testing with real dependencies, evaluation hygiene, and single-variable ablation to remove unnecessary abstractions. Use whenever designing, implementing, refactoring, or fixing code, writing or reviewing tests, replacing mocks, or running benchmarks and evals. Not for root-cause debugging alone or full PR reviews (use i-see-n)."
when_to_use: "写业务代码, 写测试, 补测试, 评审测试, 意图测试, 回归测试, 不用 mock, 消融实验, 重构代码, write tests, review tests, intent test, regression test, replace mocks, ablation, oracle test, mutant"
dispatch_intent: "Testing with real dependencies, oracle/mutant verification, evaluation hygiene, and single-variable ablation"
---

# Testing and ablation

Use requirements to decide what to test and which abstractions earn their keep; intent tests pin user-visible behavior so simplifications stay safe. When invoked during a read-only review, inherit the caller's read-only permission: inspect existing tests and evidence, identify proof gaps and counterexamples, and do not execute or edit code.

## Execution cadence and ablation

- **Run in tiers**: run tests touched by the change and its dependencies on every edit, and run the full suite periodically and at milestones so small edits stay fast without letting regressions accumulate.
- **Vertical slices and bug-fix order**: reproduce existing bugs with a failing regression test before fixing; write intent tests for new requirements once a slice settles rather than while logic is still moving. Keep existing tests passing throughout, keep new tests passing once written, and defer unrelated refactoring to a separate change.
- **Single-variable ablation vs behavioral mutation**: after each design, implementation, or refactor step, hold requirements and assertions fixed and keep the two experiment types distinct:
  1. **Structural ablation** (removing or inlining one abstraction, pairing two only when they implement the same decision or removing one alone is invalid, such as a private format writer and reader): run baseline tests, apply the simplification, re-run the same tests, and record what changed and the outcome. Before keeping a passing simplification, check for proof gaps (such as untested cancellation, restart, races, or uncertain commits); otherwise revert and re-verify before the next step.
  2. **Behavioral mutation** (removing or flipping one guard, threshold, or behavioral decision): confirm the targeted assertion fails for the expected reason, then revert and re-verify before the next step.

## Test types and seams

- **Intent**: add minimal black-box E2E scenarios for main and critical failure paths. Name each scenario after the user-visible capability (`Given / When / Then` where supported), derive expectations from requirements and literals rather than code (so tests do not mirror implementation bugs), and keep one logical assertion per test (an intent test breaking on a pure refactor is testing the wrong level).
- **Regression**: derive the contract from callers, test at the public boundary, confirm failure on unfixed code for the reported reason, then verify the fix.
- **Differential oracle**: for equivalent algorithm rewrites or hot-path optimizations, compare against a simple unoptimized oracle across edge alphabets (control bytes, encodings, mixed case), extreme limits (`-1`, `0`, caps, type max), and stack or heap fallbacks.
- **Necessity, seams, and production dispatch**: add tests only with a stated contract, credible regression, and proof gap. Test once at the strongest public seam (integration > high fan-in > leaf) so refactors stay decoupled, add a second layer only for a distinct transport or lifecycle risk, and avoid coverage padding. Distinguish testing an internal helper directly from exercising its production call-site dispatch (if the production trigger is unreachable via the public entry, record reachability and the remaining coverage gap).

## Verification, real dependencies, and eval hygiene

- **Mutant kills and non-vacuous fixtures**: pair negative assertions with a failing case so a broken setup cannot make them pass vacuously. Flip each new guard, threshold (±1), and tie-break comparator (with opposite input orders) one at a time to prove tests fail. Before asserting a guard blocked an effect, confirm the fixture triggers the unfiltered behavior with masking paths isolated. Confirm any case where a mid-test failure might not fail the test with a minimal repro instead of reasoning about it.
- **Isolation and coverage**: isolate tests from host global/system configs and inherited runtime environment (ports, proxies, `HOME`, temp dirs, app-specific env vars, Git editor) while keeping repo-local settings; verify executed test counts are non-zero so build tags or filters do not silently skip tests, and pin only contracted behavior rather than incidental tie-breaks. Use branch coverage only after these hold to list uncovered paths (failure paths first); close CI or lint coverage thresholds only with tests that pass the necessity gate, and move mechanical rules to lint or CI.
- **Real dependencies**: avoid mocks and fakes because they hide real constraints and skip client code. Use real local services or emulators with injected URLs; for remote APIs, use sandboxes or replay recorded responses at the network boundary (hand-writing only protocol faults). When project rules explicitly allow domain fakes or adapters, document the boundary they replace and the real constraints left unverified. Inject time or fake clocks (`testing/synctest`, fake timers) instead of sleeping.
- **Eval hygiene**: separate dev tuning sets from held-out sets and label dev metrics to prevent overfitting. Resample hierarchically (groups and items) for cross-group confidence intervals, and report paired latency across all queries, affected subsets, and feature-off parity. Persist long runs incrementally and publish final outputs atomically without overwriting prior results, counting skipped non-fatal boundary records.
- **Reject**: internal coupling and mocks (asserting private call shapes, counts, or order rather than contracted external side effects and final state; direct DB queries bypassing public seams), circular expectations, false-positive skips (early returns, zero-test runs, or empty outputs without checking content), vacuous negative fixtures, source-text grepping as behavior proof, and fabricated persistence fixtures.
