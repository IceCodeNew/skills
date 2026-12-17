---
name: testing-discipline
description: "Guides test-first development with intent tests, real dependencies, and single-variable ablation to remove unnecessary abstractions. Use when designing, implementing, refactoring code, or writing/reviewing tests. Not for failure diagnosis or full PR reviews."
when_to_use: "写业务代码, 实现需求, 实现功能, 改代码, 修 bug, 写测试, 补测试, 改测试, 评审测试, 意图测试, 端到端测试, 回归测试, 单元测试, 集成测试, 测试驱动, 覆盖率, 不用 mock, 设计方案, 重构代码, 消融实验, 简化设计, 去除多余抽象, implement a feature, write code, change business code, fix a bug, write tests, review tests, intent test, e2e test, regression test, unit test, integration test, TDD, red-green, coverage, replace mocks, refactor code, ablation, simplify design, remove unnecessary abstractions"
dispatch_intent: "Designing, implementing or refactoring code, simplifying a design through ablation, fixing a bug with a regression test, writing or reviewing tests, assessing coverage gaps, replacing mocks with real dependencies"
---

# Testing and ablation

Derive tests from requirements so user-visible outcomes survive simplification.

## Ablation during development

After each design, implementation, or refactoring step, test one decision at a time with requirements and assertions fixed:

1. Run baseline acceptance/intent tests.
2. Remove or bypass one abstraction (e.g., replace a factory with direct construction). Keep independent decisions separate; group abstractions only when removing either alone leaves an invalid intermediate state (e.g., private writer/reader pair), and state the shared assumption.
3. Re-verify against the same scenarios/tests and record the outcome. Keep the simpler version if all requirements hold; otherwise revert and re-verify before the next experiment.

## Test selection & seams

- **Intent tests (development)**: minimal black-box E2E acceptance scenarios per requirement (main path + critical failure paths), derived from requirements—never implementation. Name by behavior (Given/When/Then where supported), one logical assertion per test; change only when requirements change. Run touched tiers on each change, full suite at milestones.
- **Bug fixes**: draw the contract from callers' preconditions and argument shapes; write a public-interface regression test, confirm it fails on unfixed code for the reported reason, then verify the fix.
- **Necessity gate (all other tests)**: add a test only if it protects a specific behavior/invariant against a credible regression missed by existing proofs. Give each contract one primary test at its strongest boundary; add a second layer only for a distinct transport or lifecycle risk. Never test solely for coverage; enforce mechanical rules via lint/CI.
- **Seams**: test at public boundaries, prioritizing integration seams > high fan-in symbols > leaf functions. Note what each seam catches and misses.

## Execution rules

- **Red before green**: vertical slices (one seam, one failing test, minimal code to pass), ablate before the next requirement, and leave unrelated refactoring for review.
- **Independent expected values**: use specs or known literals (`expect(add(2, 3)).toBe(5)`), never repeat implementation math.
- **Negative assertions**: pair every "must not contain X" with a positive case proving it can fail; confirm with a minimal repro whenever a mid-test failure might not fail the test.
- **Coverage as diagnostic**: inspect uncovered failure paths only after the above hold; meet CI thresholds only with tests passing the necessity gate.

## Real dependencies & anti-patterns

- **No mocks or hand-written fakes**: run real local/auxiliary services or vendor sandboxes. If unavailable, replay recorded real responses at the network boundary; hand-write only protocol faults (status, timeout, drop). Inject dependencies (DB, base URL) and pass/fake time (`testing/synctest`, fake timers)—never sleep.
- **Avoid**: implementation coupling (private methods, call counts/order, direct DB bypass), circular expectations, false positives (early return/empty checks), source-text greps, and fabricated fixtures.
