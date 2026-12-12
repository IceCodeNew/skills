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
2. Try removing one abstraction. Bypassing a layer counts as removing it. If a factory can be replaced by direct construction, keep the class in use and verify the change first.
3. Group abstractions only if they implement the same decision and removing either alone leaves an invalid intermediate state. Identify the shared assumption and explain why the parts cannot be removed separately. For example, when two components communicate through a private intermediate format, removing just the writer or reader breaks their agreement. Test passing the data directly instead. Keep independent decisions separate.
4. Verify the changed design against the same scenarios and constraints, or rerun the same tests on the changed code. Record what changed and the result. If all requirements still hold, use this version as the next baseline. Otherwise undo the change and verify the restored baseline before the next experiment.

## Which tests to write

- During development: intent tests. For each requirement, a minimal set of black-box end-to-end tests asserting the user-visible outcome.
- Bug fixes: prove the bug and the fix with a regression test through the public interface.
- Any other test, unit or integration, at any stage: write it only when it passes the necessity gate below. Never write a test solely to raise coverage; a padded suite is worse than an honest gap.

## What a good test is

Test behavior through public interfaces so the tests remain valid when the implementation changes. Use one logical assertion per test. Name each test after the behavior it verifies: "A user can check out with a valid cart."

## Seams: where tests go

A seam is the public boundary you test at: the interface where behavior is observed without reaching inside. Tests live at seams, never against internals.

You can't test everything. Choose seams on the critical paths and the complex logic, not every edge case. Prefer, in order: an integration seam (proves two modules cooperate) over a high fan-in symbol over a leaf function. For each proposed seam, note in one line what it catches and what it misses. When fixing a bug, draw the contract from the outside. Read the callers to learn the preconditions and argument shapes they rely on. Write the test against that contract.

## The necessity gate

Before adding a test, answer three questions. What observable behavior, invariant or contract does it protect? What credible regression would make it fail? Why does the existing proof miss it? If you cannot identify a credible regression, omit the test. A contract gets one primary test at its strongest boundary. Do not replay the same regression at every layer it crosses. Add a second layer only for a distinct transport or lifecycle risk.

## Expected values come from an independent source

Derive expected values from the specification, a worked example or a known-good literal. Repeating the implementation's calculation can reproduce the same error in the expected value. For example, use `expect(add(2, 3)).toBe(5)` instead of `expect(add(a, b)).toBe(a + b)`.

## Rules of the loop

- Red before green. Write the failing test first and watch it fail, then write only enough code to pass it. Don't anticipate future tests or add speculative features.
- Work in vertical slices. Each cycle covers one seam, one test and the smallest implementation that passes it. Use the result to choose the next test. Do not write all tests before starting implementation. Doing so can encode unverified assumptions about behavior.
- Once the tests pass, check for unnecessary abstractions before starting the next requirement. Leave unrelated refactoring for review.
- Run each regression test against the unfixed code in an isolated checkout or fixture. Confirm it fails for the reported reason. Then verify that the same test passes with the fix.
- Negative assertions need a paired positive case. "Output must not contain X" passes forever if X was never emitted under any version. Pair it with a case proving the assertion can fail at all. The same caution applies where a failing assertion mid-test may not fail the test. Confirm such a case with a minimal repro instead of reasoning about it.

## Coverage is a diagnostic, not a quota

Only after the rules above hold, look at branch coverage — as a question, not a target. The useful output is the list of what is uncovered and why, failure paths first. If the project's CI or lint enforces a coverage threshold, close the gap. Each added test must pass the necessity gate.

If a rule in this skill can be enforced mechanically, encode it as a lint or CI check. Do not rely on discipline.

## Anti-patterns

- Implementation coupling: the test depends on private methods, internal mocks, call counts or call order. It may also bypass the public interface by querying the database directly. A refactor can then break the test without changing observable behavior.
- Circular expectations: the test repeats the implementation's calculation or compares a constant with itself.
- False positives: a test skips the relevant code, returns early or accepts empty output without checking its contents.
- Source-text proof: greps over source code, copied inventories, or assertions on call shape. It breaks on identifier-only refactors and proves nothing about behavior.
- Fabricated fixtures: a fixture that invents receipts, ordering, or a persistence path the real code never writes. The test passes against a fiction.

## Dependencies in tests

Do not use mocks or hand-written fakes. Their behavior is the test author's model of the dependency. An in-memory store lacks the unique index; a mock raises an error the real client never raises. The test passes against that model, and the code that talks to the real dependency never runs.

- Run a dependency that can run in the test environment as a real instance. Start it as an auxiliary service: a database, cache, queue, object store, or a vendor test emulator.
- For a third-party service that cannot run locally, use the vendor's sandbox where one exists. Otherwise, replay responses recorded from the real service at the network boundary. Then the code's own client, serialization and error mapping still run. Re-record them when the vendor's API changes. Hand-write only protocol-level faults: a status code, a timeout, a dropped connection.
- Time is an input that no auxiliary service can supply. Where code only reads the current time, pass the time in as a parameter. Where code waits on timeouts, backoff or tickers, control time with the runtime's fake clock. Go provides `testing/synctest`; Vitest and Jest provide fake timers. Never sleep and hope.

Pass external dependencies in rather than creating them internally. A database connection or a client with its base URL lets a test point the code at the test instance.

## Intent tests, specifically

- Derive them from the requirement, never from the implementation. Deriving an intent test from the code can turn a bug into the expected behavior.
- Keep them few: the main path of the requirement, plus at most the critical failure paths. Do not chase coverage with them, and do not grow them as the implementation grows.
- Change them only when the requirement changes. An intent test that fails after a pure refactor is testing the wrong level.
- Write them as acceptance scenarios. Name each for the user-visible capability, in Given / When / Then form where the framework allows. A user or PM can then read them. Never write a scenario by reading the implementation back; that proves the code matches itself.
- Run them in tiers. On each change, run the tests the change and its dependencies touch. Run the full set periodically and at milestones. A two-line change must not wait on the whole suite.
