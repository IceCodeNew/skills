---
name: i-see-n
description: "Routes read-only code reviews (fast/review/deep profiles) and fast-profile development across languages using isolated profile and language modules. Use whenever reviewing any diff, branch, PR, or stack, or designing, writing, or refactoring code or docs with the fast profile. Not for HTML walkthrough pages (use code-review-page) or deep review passes during development."
when_to_use: "i-see-n, fast 套件, 设计代码, 开发代码, 重构代码, 写文档, 代码评审, 评审 PR, 看看 diff, 审查分支, 堆叠 PR 评审, 消融实验, code review, review PR, fast profile, ablation"
dispatch_intent: "Route read-only code review or fast-profile development to matching profile and language modules"
---

# i-see-n

Route tasks by mode, profile, and language; read only matching files relative to this directory so unrelated rules stay out of context.

- **Review** (default, fail-closed read-only): applies to any diff, branch, PR, stack, or mixed review request. Keep diffs, measurements, and scratch outside the checkout; do not run patch commands or install deps so review stays side-effect-free.
- **Development (`fast` only)**: applies only when designing, writing, or refactoring with no review requested. Stay read-only when designing; skip `profiles/review.md` and `profiles/deep.md`.

## Profiles and languages

- **Profiles**: [`profiles/fast.md`](profiles/fast.md) (always: fast suite); [`profiles/code.md`](profiles/code.md) (code, tests, scripts, schemas, CI/build, or design only — skip on docs-only edits); [`profiles/review.md`](profiles/review.md) (review Phase 1: targets, risk checks, `Fast pass`); [`profiles/deep.md`](profiles/deep.md) (review Phase 2: deep suite, `Deep pass and ablation`, report).
- **Languages** (match from request, paths, manifests, shebangs; skip others): [`languages/c-cpp.md`](languages/c-cpp.md) (C/C++, build/sanitizer configs, Safe C/C++); [`languages/go.md`](languages/go.md) (`*.go`, `go.mod`); [`languages/python.md`](languages/python.md) (`*.py`, `pyproject.toml`, `uv`); [`languages/rust.md`](languages/rust.md) (`*.rs`, `Cargo.toml`); [`languages/shell.md`](languages/shell.md) (`*.sh`, `bash`/`zsh`, Make/Ninja/CMake/CI).

## Skill loading

- **Upstream shorthand** (`https://github.com/`): `owner/repo` → `<owner>/<repo>/tree/main/skills/<skill>`; `eos` = `IceCodeNew/the-elements-of-style`; `psiace` = `IceCodeNew/psiace-skills`; `tob` = `trailofbits/skills/tree/main/plugins/<skill>/skills/<skill>`.
- **Installed skills**: load matching installed index skills (`magpie-skills`) — read-only review/audit skills for active tier in review, or language/writing skills in dev. Exclude `i-see-n`, `code-review-page`, manual-only skills, and standalone `coding-protocol`/`keel`/`karpathy-guidelines` when `profiles/review.md` or the system prompt covers them. Combine complementary rules.
- **Missing/outdated**: use trusted local copies without overwriting local edits. Report missing/outdated URLs and any blocked checks, then continue; before installing/updating, pin a full commit SHA, get user approval, use a fresh dir per repo, verify the checked-out SHA, and stop on mismatch. Keep private code local.
