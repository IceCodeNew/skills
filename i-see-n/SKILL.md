---
name: i-see-n
description: "Code review across languages (fast/deep skill suites, contract/boundary/recovery checks, complexity deltas, ablation) and fast-suite development guidance. Use when reviewing any diff, branch, PR, or stack, or loading the fast suite to design, write, or refactor code or docs. Not for HTML walkthrough pages (use code-review-page) or running deep review passes during development."
when_to_use: "i-see-n, i-see-n fast, fast 套件, 设计代码, 开发代码, 重构代码, 写文档, 代码评审, 评审 PR, 看看 diff, 审查分支, 堆叠 PR 评审, 消融实验, 复杂度热点, code review, review diff, review PR, stacked PR review, ablation, fast suite, design code, develop code, refactor code, write docs"
dispatch_intent: "Read-only review (fast/deep passes) or fast-suite development"
---

# i-see-n

- **Review** (default, read-only): applies to any diff, branch, PR, stack, or mixed review request; keep diffs, static measurements, and scratch files outside the checkout, never run patch instructions, and never install project deps.
- **Development (`fast` suite only)**: only when the user explicitly asks to design, write, or refactor code or docs with no review requested; load matching `fast` skills below (stay read-only when only designing) and skip `deep` and `## Targets` onward.

## Skill suites

Detect languages, docs, and configs in scope from the request, paths, manifests, and shebangs; load matching `SKILL.md` and references below plus installed index skills (including `magpie-skills`) matching the mode — read-only review/audit skills for the active tier in review, or language/writing skills only in development.

Upstreams under `https://github.com/`: bare `owner/repo` → `<owner>/<repo>/tree/main/skills/<skill>`; `eos` = `IceCodeNew/the-elements-of-style`; `psiace` = `IceCodeNew/psiace-skills`; `tob` = `trailofbits/skills/tree/main/plugins/<skill>/skills/<skill>`.

- **Fast (`fast`)**:
  - **Always**: `writing-tech` (tech text), `writing-en` (English text/findings), `writing-zh` (Chinese text/explanations) — `eos`.
  - **Docs & i18n**: `writing-ja` (Japanese; `eos`); `ux-writing` (user docs/messages/help/CLI/UI; `scarletkc/agents`); `better-readme` (README; `tommy0103/better-readme-skill`).
  - **Code** (source, tests, scripts, schemas, CI/build config, or code design): `testing-discipline` (`IceCodeNew/skills/tree/master/testing-discipline`; in dev for design, coding, refactoring, and tests; in review even with no test changes — intent tests for settled requirements covering main + critical failure paths, regression tests for fixes not test-first, changed tests, anchor gaps to affected behavior); `friendly-python` (Python), `modular-go` (Go), `fast-rust` (Rust) — `psiace`; `pydantic` (Pydantic; `pydantic/skills`); `modern-python` (Python tooling/config; `tob`); `use-modern-go` (every Go change, even without CLI; `JetBrains/go-modern-guidelines/tree/main/plugin/skills/use-modern-go`); `reclaim-code-entropy` (production code: audit mode in review or read-only refactor design; in dev, apply mode only when refactoring touched/newly orphaned code, skip otherwise; `Yevanchen/reclaim-code-entropy`).
- **Deep (`deep`, all `tob`)**: `sharp-edges` (public APIs, config schemas, auth/crypto); `differential-review` (untrusted input, auth/authz, secrets); `rust-review` (Rust `unsafe`, FFI, concurrency, untrusted panics); `supply-chain-risk-auditor` (dependency manifests/lockfiles); `agentic-actions-auditor` (GitHub Actions running an AI agent).

Exclude `i-see-n`, `code-review-page`, and manual-only skills; skip standalone `coding-protocol`, `keel`, or `karpathy-guidelines` copies in review (folded below) and when the active system prompt already covers equivalent scope, contract, and boundary rules. Combine complementary rules. Keep orchestrators like `rust-review` in the main thread; delegate only independent checks a child's tools can finish within concurrency limits.

### Missing skills and tools

Use trusted installed copies; never overwrite local skill edits. Report missing/outdated skills' upstream URLs; before installing or updating, resolve a full commit SHA, get approval, use a fresh dir per repo, verify the checked-out SHA, and stop on mismatch.

For Safe C / Safe C++ development, load the `safe-c` (C) or `safe-cxx` (C++) skill when available in the current session. They ship in plugin `safe-c@safe-c-project` from https://github.com/safe-c-project/safe-c-skill; if unavailable, follow the install approval procedure above. In development, follow the skill's mode question: if the user asked for porting or assessment, chose no mode, and gives no answer, run Assess and stop with the report. Honor explicit requests to fix `safecc`/`safec++` errors. Never silence diagnostics with `__unsafe` or compiler-flag changes.

For Go, always run `use-modern-go` (resolve Go version, run `list`). If its CLI is missing, run versioned first-run setup outside the checkout after user approval, verify version, and diagnose failures. Report blocked checks and continue; never send private code externally.

## Targets

- **Local branch**: diff from merge base using requested base, else open PR base or default branch (full SHAs).
- **PRs**: resolve GitHub base/head, fetch without switching branches, and inspect/measure at the verified PR head.
- **Stacks & parallel PRs**: verify stack ancestry, review each layer against its base, and report divergence. Check parallel PR integration in a disposable worktree without resolving conflicts; attribute interactions to the responsible PR and name the other.
- **Freshness**: recheck base/head before delivery; if either moved, recapture and re-review without mixing revisions.

## Scope, boundaries and risk checks

Scale check depth to blast radius and reversibility; skip ceremony for private, local, reversible edits.

- **Risk-scaled depth**: trace callers, consumers, and failure paths beyond edited files for auth, permissions, secrets, feature-gate leaks, local devex regressions, payments, data loss, schemas/migrations, public/shared contracts, concurrency, prod config, deps, or destructive actions.
- **Diff scope**: flag lines not serving the task or required call-site, invariant, migration, recovery, or test updates (unrequested features, speculative config/deps, unrelated churn, newly orphaned code); leave pre-existing dead code alone.
- **Contracts**: exports, fields, flags, options, persisted schemas, and observables (error text, order, timing) are compatibility contracts. Flag unintended public growth, breaking changes lacking versioning/migration/cutover (consumer/data scope, retirement, recovery), and silent input widening or invented semantics (masks caller bugs and freezes accidental behavior).
- **Boundaries**: flag internal cross-module imports bypassing declared surfaces/seams, domain semantics pushed into shared layers for incidental reuse, parallel authority roots, admission bypasses, uncoordinated writers for one fact, and direct edits to generated/derived files.
- **Recovery**: for persistence, async/concurrency, external I/O, or irreversible/compensable effects, check partial/stale state, cancellation, timeout, idempotency, conflict, uncertain commit, retry, restart, and replay; flag recovery not converging to rollback, forward repair, or reconciliation.
- **Safe C / Safe C++**: review C/C++ diffs statically; do not run `safecc`/`safec++`, builds, or tests. Report missing compiler verification under checks not run. Flag diagnostics silenced with `__unsafe` (or `__unsafe` blocks lacking a reason comment or kept unnecessarily large), `_Owned`/`__counted_by`/`_Nullable` or span/bounds mismatches, and compiler-flag relaxation.
- **Suppressions**: exception baselines are shrink-only because silencing checks hides regressions. Flag new lint/type/test suppressions, weakened assertions, skipped checks, broadened baselines, or guard escapes unless the source is immutable here and records why, owner, removal condition, and residual risk.

## Fast pass

1. Apply matching `fast` skills and checks above to the diff and surrounding code; state the next-change cost for maintainability findings.
2. For each new/extended abstraction, sketch a direct replacement by tracing actual callers, values, implementations, and contracts at the captured head (behavior, ownership, errors, extension points); recommend removal only if simpler code preserves required behavior, showing evidence or open verification items.
3. Measure changed functions at merge base and head with non-executing static tools (raw output outside checkout); report function, path, complexity, source lines, and deltas, marking additions and missing data (a large number alone is not a finding).
4. Verify findings against code; grade `high`/`medium`/`low` by impact independently of confidence; merge only duplicate causes with the same fix and keep distinct same-line issues separate. Anchor each (`file`, `line`, `side` — old side for deletions) with trigger, consequence, and fix. For PRs, check PR discussion and bot comments only after independent review (to avoid anchoring), verify any missed issues, and attribute their source.

## Deep pass and ablation

Run matching `deep` audits read-only (never build, run tests, or load executable config merely to review) and verify simplifications behind medium/high findings.

Run ablations in a disposable worktree at the captured head (a worktree does not isolate permissions). Execute project code only if the user explicitly authorized execution at that revision or the sandbox blocks credentials, network, and outside writes; otherwise stay static and label it static. When permitted, run the narrowest check before and after removing one abstraction using existing toolchains/cached deps, record both outcomes (failing baseline or missing dep is inconclusive), and delete the worktree.

Reconcile both passes, correcting or withdrawing disproved findings. In standalone chat reviews, report revision range, verified findings, complexity deltas, applied skills and scope, checks run/skipped, missing checks, and remaining cleanup.
