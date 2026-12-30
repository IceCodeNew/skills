---
name: testing-discipline
description: "Guides intent, regression, differential oracle, and mutant-verified testing with real dependencies, evaluation hygiene, and single-variable ablation to remove unnecessary abstractions. Use whenever designing, implementing, refactoring, or fixing code, writing or reviewing tests, replacing mocks, or running benchmarks and evals. Not for root-cause debugging alone or full PR reviews (use i-see-n)."
when_to_use: "写业务代码, 写测试, 补测试, 评审测试, 意图测试, 回归测试, 不用 mock, 消融实验, 重构代码, write tests, review tests, intent test, regression test, replace mocks, ablation, oracle test, mutant"
dispatch_intent: "Testing with real dependencies, oracle/mutant verification, evaluation hygiene, and single-variable ablation"
---

# Testing and ablation

Use requirements to decide both what to test and which abstractions earn their keep; intent tests pin user-visible behavior so simplifications stay safe.
When invoked during a read-only review, inherit the caller's read-only permission: inspect tests and evidence, flag proof gaps and counterexamples, and do not edit or execute code.

## Execution cadence and ablation

- **Run in tiers**: run tests touched by the edit on every change, and run the full suite at milestones so feedback stays fast without letting regressions accumulate.
- **Vertical slices and bug-fix order**: reproduce existing bugs with a failing regression test before fixing; write intent tests for new requirements once a slice settles so early tests do not pin moving assumptions. Keep existing and settled tests green, and defer unrelated refactors.
- **Choose experiments by decision risk**: require ablation for a new abstraction, policy boundary, compatibility layer, security guard, or disputed design choice. Do not create an experiment for every edit or parser branch. One structural ablation and one behavioral mutation are sufficient for one decision; stop when the decision is supported, unless new evidence identifies a distinct risk. Record the decision, expected result, actual result, skipped or failed environment step, and remaining risk; a failed or unrun experiment cannot support the decision.
- **Necessity before new entities**: before adding a skill, plugin, wrapper, button, directory, or compatibility layer, exercise the strongest existing public seam and check built-in/upstream equivalents. Record why reuse fails, who owns the entity, its lifecycle, and its removal condition. A one-time operation does not justify a reusable abstraction by convenience alone.
- **Single-variable experiments**: hold requirements and assertions fixed and separate two experiments:
  - **Structural ablation**: remove or inline one abstraction (pair two only when removing one alone is invalid, such as a private writer/reader), re-run baseline tests, and record the outcome.
    - Check for proof gaps (cancellation, restart, races, uncertain commits) before keeping a passing simplification; otherwise revert and re-verify.
  - **Behavioral mutation**: flip one guard, boundary threshold, or ordering rule at a time to prove the targeted assertion fails for the expected reason, then revert and re-verify.

## Test types and seams

- **Intent tests**: write minimal black-box E2E scenarios for main and critical failure paths. Name each after the user-visible capability, derive expectations from requirements and literals (not implementation code), and keep one logical assertion per test so pure refactors do not break them.
- **Regression tests**: derive the contract from callers, test at the public boundary, confirm failure on unfixed code for the reported reason, then verify the fix.
- **Differential oracle**: for equivalent algorithm rewrites or hot-path optimizations, compare against a simple reference implementation across edge inputs, boundary limits, and fallback paths.
- **Necessity and seams**: add tests only within the documented contract and threat model where a credible regression and proof gap exist (omit explicit non-goals and coverage padding).
  - Test once at the strongest public seam (`integration > high fan-in > leaf`); add a second layer only for a distinct transport or lifecycle risk.
- **Production dispatch**: distinguish unit-testing an internal helper from exercising its public call-site dispatch; if the production trigger is unreachable via the public entry, record the remaining coverage gap.

## Verification, real dependencies, and evals

- **Non-vacuous assertions**: pair every negative assertion with a failing case so broken setup cannot make it pass vacuously.
  - Before asserting a guard blocked an effect, verify the fixture triggers the unfiltered behavior with masking paths isolated, and confirm uncertain mid-test failures with a minimal repro.
- **Environment isolation**: isolate tests from host configs and inherited env vars (ports, proxies, `HOME`, temp dirs, app vars, Git editor) while keeping repo-local settings.
  - Verify executed test counts are non-zero so filters or build tags do not silently skip suites, and pin only contracted behavior rather than incidental tie-breaks.
- **Coverage as diagnostic**: inspect branch coverage only after the rules above hold, listing uncovered failure paths first. Close CI thresholds only with tests that pass the necessity gate, and move mechanical rules into lint or CI.
- **Real dependencies**: avoid mocks and hand-written fakes because they skip client code and miss real constraints (unique indexes, real error paths).
  - Prefer real local services or emulators; for remote APIs, use sandboxes or replay recorded responses at the network boundary (hand-writing only protocol faults).
  - When project rules permit domain fakes, document the boundary replaced and constraints left unverified; inject clocks or fake timers (`testing/synctest`, Vitest/Jest fake timers) instead of sleeping.
- **Eval hygiene**: separate tuning sets from held-out sets and label dev-only metrics to avoid overfitting. Compare baseline and candidate under matched conditions (including feature-off paths), avoid overwriting prior artifacts on long runs, and report skipped or failed cases explicitly.
- **Avoid brittle proofs**: do not couple tests to private call shapes/counts, direct DB queries bypassing public seams, source-text grepping as behavior proof, or fabricated persistence fixtures.
