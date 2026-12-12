---
name: testing-discipline
description: "Guides test-first development with intent tests, real dependencies and ablation experiments to remove unnecessary abstractions. Use when designing, implementing, changing or refactoring code, or writing or reviewing tests. Not for diagnosing a failure or reviewing an entire pull request."
when_to_use: "写业务代码, 实现需求, 实现功能, 改代码, 修 bug, 写测试, 补测试, 改测试, 评审测试, 意图测试, 端到端测试, 回归测试, 单元测试, 集成测试, 测试驱动, 覆盖率, 不用 mock, 设计方案, 重构代码, 消融实验, 简化设计, 去除多余抽象, implement a feature, write code, change business code, fix a bug, write tests, review tests, intent test, e2e test, regression test, unit test, integration test, TDD, red-green, coverage, replace mocks, refactor code, ablation, simplify design, remove unnecessary abstractions"
dispatch_intent: "Designing, implementing or refactoring code, simplifying a design through ablation, fixing a bug with a regression test, writing or reviewing tests, assessing coverage gaps, replacing mocks with real dependencies"
---

# Testing and ablation

Use each requirement to decide what to test and which parts of the design to keep. An intent test captures the outcome that must survive simplification.

## Ablation during development

After each design, implementation or refactoring step, test one design decision at a time. State what should still work without it. Keep required behavior, constraints and test assertions fixed.

1. Establish a baseline with the acceptance scenarios or the affected tests, including intent tests.
2. Try removing one abstraction. Bypassing a layer counts as removing it. If a factory can be replaced by direct construction, keep the class in use and verify that change before considering the class.
3. Group abstractions only if they implement the same decision and removing either alone leaves an invalid intermediate state. Identify the shared assumption and explain why the parts cannot be removed separately. For example, when two components communicate through a private intermediate format, removing just the writer or reader breaks their agreement. Test passing the data directly instead. Keep independent decisions separate.
4. Verify the changed design against the same scenarios and constraints, or rerun the same tests on the changed code. Record what changed and the result. If all requirements still hold, use this version as the next baseline. Otherwise undo the change and verify the restored baseline before the next experiment.

## Which tests to write

- During development: intent tests. For each requirement, a minimal set of black-box end-to-end tests asserting the user-visible outcome.
- Bug fixes: prove the bug and the fix with a regression test through the public interface.
- Any other test, unit or integration, at any stage: write it only when it passes the necessity gate below. Never write a test solely to raise coverage; a padded suite is worse than an honest gap.

## What a good test is

Tests verify behavior through public interfaces, not implementation details. Code can change entirely; tests shouldn't. A good test reads like a specification: "user can checkout with valid cart" tells you exactly what capability exists, and it survives refactors because it doesn't care about internal structure. One logical assertion per test. Test names describe WHAT, not HOW.

## Seams: where tests go

A seam is the public boundary you test at: the interface where behavior is observed without reaching inside. Tests live at seams, never against internals.

You can't test everything. Choose seams on the critical paths and the complex logic, not every edge case. Prefer, in order: an integration seam (proves two modules cooperate) over a high fan-in symbol over a leaf function. For each proposed seam, note in one line what it catches and what it misses. When fixing a bug, draw the contract from the outside: read the callers to learn the preconditions and argument shapes they actually rely on, and write the test against that observed contract.

## The necessity gate

Before adding a test, answer three questions: what observable behavior, invariant, or independent contract does it protect; what credible regression would make it fail; and why the existing proof misses it. A test with no answer to the second question pins nothing. A contract gets one primary test at its strongest boundary: do not replay the same regression at every layer it crosses, and add a second layer only for a distinct transport or lifecycle risk.

## Expected values come from an independent source

Never compute the expected value the way the code computes it (`expect(add(a, b)).toBe(a + b)`, an expected total built with the same reduce). Such a test passes by construction and can never disagree with the code. Expected values come from the spec, a worked example, or a known-good literal.

## Rules of the loop

- Red before green. Write the failing test first and watch it fail, then write only enough code to pass it. Don't anticipate future tests or add speculative features.
- One slice at a time. One seam, one test, one minimal implementation per cycle. Work in vertical slices: each test is a tracer bullet that responds to what the last cycle taught you. Never write all the tests first and then all the implementation — bulk tests verify imagined behavior and commit to a test structure before the implementation is understood.
- Once the tests pass, check for unnecessary abstractions before starting the next requirement. Leave unrelated refactoring for review.
- Red-green must be run, not assumed. For a regression test, run it against the unfixed code in an isolated temporary checkout or fixture, then against the fix. A regression test that has only ever been observed passing pins nothing.
- Negative assertions need a paired positive case. "Output must not contain X" passes forever if X was never emitted under any code version; pair it with a case proving the assertion can fail at all. The same caution applies to any framework where a failing assertion mid-test may not fail the test — confirm with a minimal repro rather than reasoning about it.

## Coverage is a diagnostic, not a quota

Only after the rules above hold, look at branch coverage — as a question, not a target. The useful output is the list of what is uncovered and why, failure paths first. If the project's CI or lint enforces a coverage threshold, close the gap with tests that each pass the necessity gate.

Where any rule in this skill can be enforced mechanically, encode it as a lint or CI check instead of relying on discipline.

## Anti-patterns

- Implementation-coupled: mocks internal collaborators, tests private methods, asserts on call counts or order, or verifies through a side channel (querying the database instead of using the interface). The tell: the test breaks when you refactor but behavior hasn't changed.
- Tautological: the assertion recomputes the expected value the way the code does, or asserts a constant equal to itself.
- Hollow green: a test that passes without exercising the real path — skipped cases, early returns, assertions that are true on empty output.

- Source-text proof: greps over source code, copied inventories, or assertions on call shape. It breaks on identifier-only refactors and proves nothing about behavior.
- Fabricated fixtures: a fixture that invents receipts, ordering, or a persistence path the real code never writes. The test passes against a fiction.

## Dependencies in tests

Do not use mocks or hand-written fakes. Their behavior is the test author's model of the dependency: an in-memory store without the unique index, or a mock that raises an error the real client never raises. The test passes against that model, and the code that talks to the real dependency never runs.

- Run a dependency that can run in the test environment as a real instance, started as an auxiliary service: a database, cache, queue, object store, or an emulator that its vendor ships for testing.
- For a third-party service that cannot run locally, use the vendor's sandbox where one exists. Otherwise, replay responses recorded from the real service at the network boundary, so the code's own client, serialization, and error mapping still run. Re-record them when the vendor's API changes. Hand-write only protocol-level faults: a status code, a timeout, a dropped connection.
- Time is an input that no auxiliary service can supply. Where code only reads the current time, pass the time in as a parameter. Where code waits on timeouts, backoff, or tickers, control time with the fake clock of the runtime or test framework, such as Go's `testing/synctest` or the fake timers of Vitest and Jest. Never sleep and hope.

Design boundaries for this: pass external dependencies in, such as a database connection or a client with its base URL, rather than creating them internally, so a test can point the code at the test instance.

## Intent tests, specifically

- Derive them from the requirement, never from the implementation. An intent test written from the agent's own reading of the code is circular: it locks the agent's misunderstanding in as the target.
- Keep them few: the main path of the requirement, plus at most the critical failure paths. Do not chase coverage with them, and do not grow them as the implementation grows.
- Change them only when the requirement changes. An intent test that fails after a pure refactor is testing the wrong level.
- Write them as acceptance scenarios: name them for the user-visible capability, in Given / When / Then form where the framework allows, so a user or PM can read them. Never write a scenario by reading the implementation back — that proves the code matches itself.
- Run them in tiers: on each change, run the tests the change and its dependencies actually touch; run the full set periodically and at milestones. A two-line change must not wait on the whole suite.
