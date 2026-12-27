---
name: testing-discipline
description: "Guides testing settled behavior with intent tests, real dependencies, and single-variable ablation experiments to remove unnecessary abstractions. Use when designing, implementing, changing, or refactoring code, or writing or reviewing tests. Not for diagnosing a failure or reviewing an entire pull request."
when_to_use: "写业务代码, 实现需求, 实现功能, 改代码, 修 bug, 写测试, 补测试, 改测试, 评审测试, 意图测试, 端到端测试, 回归测试, 单元测试, 集成测试, 覆盖率, 不用 mock, 设计方案, 重构代码, 消融实验, 简化设计, 去除多余抽象, implement a feature, write code, change business code, fix a bug, write tests, review tests, intent test, e2e test, regression test, unit test, integration test, coverage, replace mocks, refactor code, ablation, simplify design, remove unnecessary abstractions"
dispatch_intent: "Designing, implementing or refactoring code, simplifying a design through ablation, fixing a bug with a regression test, writing or reviewing tests, assessing coverage gaps, replacing mocks with real dependencies"
---

# Testing and ablation

Use requirements to decide both what to test and which parts of a design earn their keep. An intent test captures the user-visible outcome that must survive simplification.

## Ablation during development

After each design, implementation, or refactoring step, test one design decision at a time with required behavior, constraints, and test assertions held fixed:

1. Establish a baseline by running the acceptance scenarios or affected tests (including intent tests).
2. Remove or bypass one abstraction — for example, replace a factory with direct construction while keeping the underlying class in use. Keep independent decisions separate. Group abstractions only when they implement the same decision and removing either alone leaves an invalid intermediate state (such as a private intermediate format's writer and reader, which you can test replacing with direct data passing); state the shared assumption explicitly.
3. Re-verify against the same scenarios and tests, and record what changed and the outcome. Keep the simpler version as the new baseline if all requirements hold; otherwise revert and re-verify the baseline before the next experiment.

## Which tests to write and where

- **Intent tests (new requirements)**: once a requirement's behavior and code have settled, write a minimal set of black-box end-to-end acceptance scenarios covering the main path plus critical failure paths, and keep them passing afterward. Derive expectations from requirements rather than implementation details, because deriving from code can turn a bug into the expected behavior. Name each scenario after the user-visible capability (Given / When / Then where supported), keep one logical assertion per test, and change intent tests only when requirements change (an intent test breaking on a pure refactor is testing the wrong level).
- **Regression tests (bug fixes)**: draw the contract from the outside by reading callers for the preconditions and argument shapes they rely on. Write a regression test through the public interface, confirm it fails on the unfixed code for the reported reason (in an isolated checkout or fixture), then verify the fix.
- **Differential oracle tests (algorithm rewrites and optimizations)**: when replacing an algorithm or optimizing a hot path for equivalent output, compare against a simple unoptimized reference oracle over small edge alphabets (control bytes, encodings, mixed case), extreme limits (`-1`, `0`, cap boundaries, type max), and fast/slow fallback transitions (such as stack-to-heap thresholds).
- **The necessity gate (any other test)**: add a unit or integration test only after answering three questions — what observable contract or invariant it protects, what credible regression would break it, and why existing proof misses it. Give each contract one primary test at its strongest boundary rather than replaying the same regression at every layer; add a second layer only for a distinct transport or lifecycle risk. Never write a test solely to raise coverage — a padded suite hides real gaps.
- **Seams**: test only at public boundaries so tests remain valid across refactors. Prioritize critical paths and complex logic in order: integration seams (proving modules cooperate) > high fan-in symbols > leaf functions. Note in one line what each chosen seam catches and what it misses.

## Execution loop and diagnostics

- **Lock settled behavior in vertical slices**: implement and confirm one vertical slice at a time, then lock its settled behavior in tests (main path plus critical failure paths) rather than writing tests while the logic is still moving — premature tests pin unverified assumptions and force repeated rewrites. Keep existing tests passing throughout, keep new tests passing once written, ablate unnecessary abstractions before the next requirement, and leave unrelated refactoring for review.
- **Run in tiers**: run the tests touched by the change and its dependencies on every edit, and run the full suite periodically and at milestones so a small change does not wait on everything.
- **Independent expected values**: derive expected values from the specification, a worked example, or known literals (`expect(add(2, 3)).toBe(5)`, not `expect(add(a, b)).toBe(a + b)`), because repeating the implementation's calculation reproduces the same bug.
- **Paired positive cases, mutant kills, and non-vacuous fixtures**: pair every negative assertion ("output must not contain X") with a case proving it can fail. Verify new guards, thresholds (±1), and tie-break comparators (in opposite input orders) by flipping one condition at a time and confirming the test fails. Before asserting a guard blocked an effect, assert that the fixture triggers without the guard (for example, an unrelated item has a positive base score, not zero) and produces the target input shape (for example, a pure deletion hunk with zero added lines), isolating parallel paths that could mask the signal. Confirm any case where a mid-test failure might not fail the test with a minimal repro.
- **Environment isolation and contract-only assertions**: isolate tests from host global and system configuration (such as global Git ignore or config, or inherited tool environment variables) while preserving repository-local test settings. Pin only contracted behavior, not incidental tie-breaks that valid future improvements may change.
- **Coverage as a diagnostic**: inspect branch coverage only after the rules above hold, listing what is uncovered and why (failure paths first). When CI or lint requires a threshold, close the gap only with tests that pass the necessity gate. Encode mechanical rules in lint or CI rather than relying on discipline.

## Real dependencies

Avoid mocks and hand-written fakes. They reflect the test author's model rather than the dependency — an in-memory store lacks the unique index, a mock raises an error the real client never raises, and the code talking to the real dependency never executes.

- Run locally runnable dependencies as real instances or auxiliary services (database, cache, queue, object store, or vendor emulator), passing connections or base URLs in so tests can point at the test instance.
- For third-party services that cannot run locally, use the vendor's sandbox when available; otherwise replay responses recorded from the real service at the network boundary so your client, serialization, and error mapping still run (re-record when the API changes). Hand-write only protocol-level faults (status code, timeout, dropped connection).
- Pass current time as a parameter when code only reads it, and use the runtime's fake clock (`testing/synctest` in Go, fake timers in Vitest/Jest) for timeouts, backoff, or tickers rather than sleeping.

## Evaluation and benchmark hygiene

- **Development vs held-out sets**: separate datasets used to tune thresholds or rules from independent held-out datasets; label development-set numbers explicitly and base generalization claims on held-out runs.
- **Hierarchical intervals and dual latency**: resample hierarchically across groups (such as repositories or tenants) and items for confidence intervals; report paired latency over both all queries and the affected subset, plus feature-off baseline parity.
- **Incremental atomic output**: in long-running benchmark or replay scripts, flush completed records to a separate `.partial` file and atomically publish the final output only after completion with no-overwrite protection; classify and skip known non-fatal boundary records with a count instead of discarding completed work.

## Anti-patterns

- **Implementation coupling**: depending on private methods, internal mocks, call counts/order, or direct database queries that bypass the public interface causes pure refactors to break tests without behavior changes.
- **Circular expectations**: repeating the implementation's calculation or comparing a constant with itself proves nothing.
- **False positives**: skipping the target code, returning early, or accepting empty output without checking contents lets bugs pass silently.
- **Vacuous negative fixtures**: asserting "X did not happen" when the input could never trigger X (or never entered the target branch) leaves guard regressions undetected.
- **Source-text proof**: grepping source files or asserting call shapes breaks on identifier renames and proves nothing about runtime behavior.
- **Fabricated fixtures**: inventing receipts, ordering, or persistence paths that the real code never writes tests against a fiction.
