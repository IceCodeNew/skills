---
name: i-see-n
description: "Routes read-only code reviews (fast, review, and deep profiles) and fast-profile development or bug fixes across languages using isolated profile and language modules. Use whenever reviewing any diff, branch, PR, or stack, or designing, writing, fixing, or refactoring code or docs with the fast profile (including Safe C/C++ porting or compiler error fixes). Not for HTML walkthrough pages (use code-review-page) or deep review passes during development."
when_to_use: "i-see-n, fast 套件, 设计代码, 开发代码, 修复代码, 修 bug, 重构代码, 写文档, 代码评审, 评审 PR, 看看 diff, 审查分支, 堆叠 PR 评审, 消融实验, safecc, safec++, Safe C, Safe C++, code review, review PR, fast profile, fix bug, ablation"
dispatch_intent: "Route read-only code review or fast-profile development and fixes to matching profile and language modules"
---

# i-see-n

Load only the profile and language files below that match the active task so unrelated language or review rules do not crowd the context.
When an explicit skill checkout is given, read files relative to that checkout rather than an older installed copy so versions do not mix.

## Modes

- **Review (default, read-only)**: applies to any diff, branch, PR, stack, or standalone file review.
  - Run Phase 1 ([`profiles/review.md`](profiles/review.md)) then Phase 2 ([`profiles/deep.md`](profiles/deep.md)) by default; stop after Phase 1 when asked for a fast-only review.
  - Stay strictly read-only: do not mutate the checkout, run patch commands, install dependencies, or build/execute untrusted code merely to review.
  - Keep any scratch output outside the checkout; when no network fetch or temp writes are permitted, inspect existing local Git objects in memory and report skipped checks.
- **Review-then-fix**: when the user explicitly authorizes fixing after reviewing, finish the read-only review first to verify findings, then switch to `fast` development for approved fixes.
- **Development (`fast` only)**: applies when designing, coding, fixing, or refactoring without a review request. Stay read-only while designing, and skip `profiles/review.md` and `profiles/deep.md`.

## Profiles and languages

Load profiles by mode:

- [`profiles/fast.md`](profiles/fast.md): load in both development and review.
- [`profiles/code.md`](profiles/code.md): load in development for code, tests, scripts, schemas, CI, build, or design edits (skip on docs-only edits and in review).
- [`profiles/review.md`](profiles/review.md): load in review Phase 1.
- [`profiles/deep.md`](profiles/deep.md): load in review Phase 2.

Load language modules only from actually changed files, traced call paths, shebangs, or an explicit language request (ignore unrelated root manifests; skip all on docs-only edits):

- [`languages/c-cpp.md`](languages/c-cpp.md): C/C++, C/C++ build or sanitizer configs, Safe C/C++.
- [`languages/go.md`](languages/go.md): `*.go`, `go.mod`.
- [`languages/python.md`](languages/python.md): `*.py`, `pyproject.toml`, `uv`.
- [`languages/rust.md`](languages/rust.md): `*.rs`, `Cargo.toml`.
- [`languages/shell.md`](languages/shell.md): `*.sh`, `bash`/`zsh`, Make/Ninja/CMake/CI scripts.
- [`languages/typescript.md`](languages/typescript.md): `*.ts`, `*.tsx`, `*.js`, `*.jsx`, `package.json`.

## Skill loading

- **Upstream shorthand** (`https://github.com/`): `owner/repo` → `<owner>/<repo>/tree/main/skills/<skill>`; `eos` = `IceCodeNew/the-elements-of-style`; `psiace` = `IceCodeNew/psiace-skills`; `tob` = `trailofbits/skills/tree/main/plugins/<skill>/skills/<skill>`.
- **Installed skills**: load matching installed index skills (`magpie-skills`) for the active tier, combining complementary rules.
  - Exclude `i-see-n`, `code-review-page`, manual-only skills, and standalone `coding-protocol`/`keel`/`karpathy-guidelines` when `profiles/review.md` or the system prompt already covers them.
- **Missing or outdated skills**: prefer trusted local copies without overwriting local edits, report missing URLs or blocked checks, and continue.
  - Before installing or updating any external skill, pin a full commit SHA, obtain user approval, clone into a fresh directory, verify the checked-out SHA, and keep private code local.
