---
name: i-see-n
description: "Routes read-only code reviews (fast, review, and deep profiles) and fast-profile development or bug fixes across languages using isolated profile and language modules. Use whenever reviewing any diff, branch, PR, or stack, or designing, writing, fixing, or refactoring code or docs with the fast profile (including Safe C/C++ porting or compiler error fixes). Not for HTML walkthrough pages (use code-review-page) or deep review passes during development."
when_to_use: "i-see-n, fast 套件, 设计代码, 开发代码, 修复代码, 修 bug, 重构代码, 写文档, 代码评审, 评审 PR, 看看 diff, 审查分支, 堆叠 PR 评审, 消融实验, safecc, safec++, Safe C, Safe C++, code review, review PR, fast profile, fix bug, ablation"
dispatch_intent: "Route read-only code review or fast-profile development and fixes to matching profile and language modules"
---

# i-see-n

Route tasks by mode, profile, and language; read only matching files relative to this directory (prefer an explicitly specified skill checkout over an older installed copy so versions do not mix).

- **Review** (default, fail-closed read-only): applies to any diff, branch, PR, stack, or standalone file review. Runs Phase 1 (`profiles/review.md`) then Phase 2 (`profiles/deep.md`) by default; stop after Phase 1 when the user explicitly requests a fast-only review. Keep diffs, measurements, and scratch outside the checkout, and do not run patch commands or install dependencies. When strictly read-only (no network fetch, worktree creation, or temp-file writes), inspect existing local objects in memory, report static coverage and skipped checks, and do not cross read-only boundaries to satisfy a checklist.
- **Mixed review-then-fix**: when the user explicitly authorizes reviewing and fixing, complete read-only review first to verify findings, then transition explicitly to `fast` development for authorized fixes. Strictly read-only requests never transition.
- **Development (`fast` only)**: applies when designing, writing, fixing, or refactoring with no review requested (or after transitioning from verified review findings). Stay read-only when designing; skip `profiles/review.md` and `profiles/deep.md`.

## Profiles and languages

- **Profiles**:
  - [`profiles/fast.md`](profiles/fast.md): always load (fast suite).
  - [`profiles/code.md`](profiles/code.md): development code, tests, scripts, schemas, CI, build, or design changes only (skip on docs-only edits and in review, where `profiles/review.md` covers code checks).
  - [`profiles/review.md`](profiles/review.md): review Phase 1 (targets, risk checks, verification checklist, `Fast pass`).
  - [`profiles/deep.md`](profiles/deep.md): review Phase 2 (deep suite, `Deep pass and ablation`, report).
- **Languages** (match from actually changed files, traced call paths, shebangs, or explicit language request rather than unrelated root manifests; skip all on docs-only edits or diffs; for languages without a module below, rely on profiles and matching installed skills):
  - [`languages/c-cpp.md`](languages/c-cpp.md): C/C++, C/C++ build or sanitizer configs, Safe C/C++.
  - [`languages/go.md`](languages/go.md): `*.go`, `go.mod`.
  - [`languages/python.md`](languages/python.md): `*.py`, `pyproject.toml`, `uv`.
  - [`languages/rust.md`](languages/rust.md): `*.rs`, `Cargo.toml`.
  - [`languages/shell.md`](languages/shell.md): `*.sh`, `bash`/`zsh`, Make/Ninja/CMake/CI scripts.
  - [`languages/typescript.md`](languages/typescript.md): `*.ts`, `*.tsx`, `*.js`, `*.jsx`, `package.json`.

## Skill loading

- **Upstream shorthand** (`https://github.com/`): `owner/repo` → `<owner>/<repo>/tree/main/skills/<skill>`; `eos` = `IceCodeNew/the-elements-of-style`; `psiace` = `IceCodeNew/psiace-skills`; `tob` = `trailofbits/skills/tree/main/plugins/<skill>/skills/<skill>`.
- **Installed skills**: load matching installed index skills (`magpie-skills`) — read-only review/audit skills for the active tier in review, or language/writing skills in development. Exclude `i-see-n`, `code-review-page`, manual-only skills, and standalone `coding-protocol`/`keel`/`karpathy-guidelines` when `profiles/review.md` or the system prompt covers them. Combine complementary rules.
- **Missing or outdated**: use trusted local copies without overwriting local edits. Report missing or outdated URLs and any blocked checks, then continue; before installing or updating, pin a full commit SHA, get user approval, use a fresh directory per repo, verify the checked-out SHA, and stop on mismatch. Keep private code local.
