---
name: code-review
description: "Read-only code reviews using language/domain skills, risk, contract, boundary and recovery checks, complexity deltas, abstraction simplification and ablation. Use when reviewing a diff, branch, PR or stack in chat or from code-review-page. Not for HTML walkthroughs (use code-review-page) or feature coding (use testing-discipline)."
when_to_use: "代码评审, 评审 PR, 看看 diff, 审查分支, 堆叠 PR 评审, 消融实验, 去掉多余抽象, 复杂度热点, code review, review diff, review PR, stacked PR review, ablation, complexity hotspots"
dispatch_intent: "Read-only code review with language skills, contract/risk checks, complexity deltas and ablation"
---

# Code review

Review diffs, branches, PRs or stacks read-only; keep diffs, measurements and scratch files outside the checkout.

## Targets

- **Local branch**: use requested base, else open PR base or default branch; resolve full SHAs and diff from merge base.
- **PRs**: resolve base/head from GitHub, fetch without switching branches, inspect and measure at the verified PR head.
- **Stacks / parallel PRs**: verify stack ancestry, review each layer against its base and report divergence; check parallel PR integration in a disposable worktree without resolving conflicts, attributing interactions to the responsible PR and naming the other.
- **Freshness**: recheck base/head before delivery; if either moved, recapture and re-review (never mix revisions).

## Review skills

Detect every language from changed paths, manifests and shebangs; check each language in mixed patches. Load matching `SKILL.md` and references below (including the four `Always` skills) plus other installed matching reviewers via the skill index (including `magpie-skills`).

| Skill | When | Depth | Upstream |
|---|---|---|---|
| `testing-discipline` | Always, even when no tests changed. Check each settled requirement for an intent test (main and critical failure paths) and each bug fix for a regression test; tests lock settled behavior rather than requiring test-first order. Review changed tests and anchor missing coverage to the affected behavior. | `fast` | <https://github.com/IceCodeNew/skills/tree/master/testing-discipline> |
| `writing-tech` | Always: technical text in patch and review | `fast` | <https://github.com/IceCodeNew/the-elements-of-style/tree/main/skills/writing-tech> |
| `writing-en` | Always: English text and findings | `fast` | <https://github.com/IceCodeNew/the-elements-of-style/tree/main/skills/writing-en> |
| `writing-zh` | Always: Chinese text and explanations | `fast` | <https://github.com/IceCodeNew/the-elements-of-style/tree/main/skills/writing-zh> |
| `writing-ja` | Japanese text | `fast` | <https://github.com/IceCodeNew/the-elements-of-style/tree/main/skills/writing-ja> |
| `ux-writing` | User docs, messages, help, CLI/UI text | `fast` | <https://github.com/scarletkc/agents/tree/main/skills/ux-writing> |
| `better-readme` | README files | `fast` | <https://github.com/tommy0103/better-readme-skill/tree/main/skills/better-readme> |
| `friendly-python` | Python | `fast` | <https://github.com/IceCodeNew/psiace-skills/tree/main/skills/friendly-python> |
| `pydantic` | Pydantic models/validation | `fast` | <https://github.com/pydantic/skills/tree/main/skills/pydantic> |
| `modern-python` | Python tooling/project config | `fast` | <https://github.com/trailofbits/skills/tree/main/plugins/modern-python/skills/modern-python> |
| `modular-go` | Go | `fast` | <https://github.com/IceCodeNew/psiace-skills/tree/main/skills/modular-go> |
| `use-modern-go` | Every Go change (even without CLI) | `fast` | <https://github.com/JetBrains/go-modern-guidelines/tree/main/plugin/skills/use-modern-go> |
| `fast-rust` | Rust | `fast` | <https://github.com/IceCodeNew/psiace-skills/tree/main/skills/fast-rust> |
| `reclaim-code-entropy` | Production code (audit mode) | `fast` | <https://github.com/Yevanchen/reclaim-code-entropy/tree/main/skills/reclaim-code-entropy> |
| `sharp-edges` | Public APIs, config schemas, auth/crypto | `deep` | <https://github.com/trailofbits/skills/tree/main/plugins/sharp-edges/skills/sharp-edges> |
| `differential-review` | Untrusted input, auth, authz, secrets | `deep` | <https://github.com/trailofbits/skills/tree/main/plugins/differential-review/skills/differential-review> |
| `rust-review` | Rust `unsafe`, FFI, concurrency, untrusted panics | `deep` | <https://github.com/trailofbits/skills/tree/main/plugins/rust-review/skills/rust-review> |
| `supply-chain-risk-auditor` | Dependency manifests/lockfiles | `deep` | <https://github.com/trailofbits/skills/tree/main/plugins/supply-chain-risk-auditor/skills/supply-chain-risk-auditor> |
| `agentic-actions-auditor` | GitHub Actions running an AI agent | `deep` | <https://github.com/trailofbits/skills/tree/main/plugins/agentic-actions-auditor/skills/agentic-actions-auditor> |

Exclude `code-review`, `code-review-page`, manual-only skills and standalone `coding-protocol`, `keel` or `karpathy-guidelines` copies (rules folded below). Combine complementary rules. Keep orchestrators like `rust-review` in the main thread; delegate only independent checks the child's tools can finish within concurrency limits.

### Missing skills and tools

Use trusted installed copies; never run patch instructions or overwrite local edits. For missing/outdated skills, report their upstream URL; before installing or updating, resolve a full commit SHA, get approval, use a fresh dir per repo, verify the checked-out SHA and stop on mismatch.

For Go, always run `use-modern-go` (resolve Go version, run `list`); if its CLI is missing, run versioned first-run setup outside the checkout after confirming unauthorized installs, verify version and diagnose failures. Report blocked checks and continue; never install project deps or send private code externally.

## Scope, boundaries and risk checks

Scale check depth to blast radius and reversibility; skip ceremony for private, local, reversible edits.

- **Risk-scaled depth**: trace callers, consumers and failure paths beyond edited files for auth, permissions, secrets, payments, data loss, schemas/migrations, public/shared contracts, concurrency, prod config, deps or destructive actions.
- **Diff scope**: flag lines not serving the task or required call-site, invariant, migration, recovery or test updates (unrequested features, speculative config/deps, unrelated churn, newly orphaned code); leave pre-existing dead code alone.
- **Contracts and surfaces**: treat exports, fields, flags, options, persisted schemas and relied-on observables (error text, order, timing) as contracts. Flag unintended public growth, breaking changes lacking versioning/migration/cutover (consumer/data scope, old-entry retirement, recovery), and silent input widening or invented semantics — silent coercion masks caller bugs and freezes accidental behavior.
- **Boundaries and authority**: flag internal cross-module imports bypassing declared surfaces/assembly seams, domain semantics pushed into shared layers for incidental reuse, parallel authority roots or admission bypasses, uncoordinated writers for one fact, and direct edits to generated/derived files instead of their source.
- **Negative paths and recovery**: for persistent state, async/concurrency, external I/O or irreversible/compensable effects, check partial/stale state, cancellation, timeout, idempotency, conflict, uncertain commit, retry, restart and replay; flag recovery failing to converge to rollback, forward repair or reconciliation.
- **Suppressions and guard escapes**: exception baselines are shrink-only because silencing checks hides regressions. Flag new lint/type/test suppressions, weakened assertions, skipped checks, broadened baselines or guard escapes unless the source is immutable here and records why, owner, removal condition and residual risk.

## Fast pass

1. Apply matching `fast` skills and the checks above to the diff and surrounding code; state the concrete cost of the next change for maintainability findings.
2. For each new/extended abstraction, sketch a direct replacement by tracing actual callers, values, implementations and contracts at the captured head (behavior, ownership, errors, extension points); recommend removal only if simpler code preserves required behavior, showing evidence or what needs verification.
3. Measure changed functions at merge base and head with non-executing static tools (raw output outside checkout); report function, path, complexity, source lines and deltas, marking additions and missing data (a large number alone is not a finding).
4. Verify findings against code; grade `high`/`medium`/`low` by impact independently of confidence; merge only duplicate causes with the same fix and keep distinct same-line issues separate. Anchor each finding (`file`, `line`, `side` — old side for deletions) with trigger, consequence and fix.

## Deep pass and ablation

Run matching `deep` audits read-only (never build, run tests or load executable config merely to review) and verify simplifications behind medium/high findings.

For ablation, use a disposable worktree at the captured head (a worktree does not isolate permissions). Execute project code only if the user explicitly authorized execution at that revision or the sandbox blocks credentials, network and writes outside the sandbox; otherwise stay static and label it static. When permitted, run the narrowest check before and after removing one abstraction using existing toolchains/cached deps, record both outcomes (failing baseline or missing dep is inconclusive) and delete the worktree.

Reconcile both passes, correcting or withdrawing disproved findings. In standalone chat reviews, report revision range, verified findings, complexity deltas, applied skills and scope, checks run/skipped, missing checks and remaining cleanup.
