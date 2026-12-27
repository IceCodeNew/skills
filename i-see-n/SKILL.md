---
name: i-see-n
description: "Routes code review (fast and deep profiles) and fast-profile development across languages, isolating profile workflows and language-specific rules into separate modules. Use when reviewing any diff, branch, PR, or stack, or loading the fast profile to design, write, or refactor code or docs. Not for HTML walkthrough pages (use code-review-page) or running deep review passes during development."
when_to_use: "i-see-n, i-see-n fast, fast 套件, 设计代码, 开发代码, 重构代码, 写文档, 代码评审, 评审 PR, 看看 diff, 审查分支, 堆叠 PR 评审, 消融实验, 复杂度热点, code review, review diff, review PR, stacked PR review, ablation, fast suite, fast profile, design code, develop code, refactor code, write docs"
dispatch_intent: "Route read-only review (fast/deep profiles) or fast-profile development to matching profile and language modules"
---

# i-see-n

Route every task by mode, profile, and language. Paths below are relative to this skill directory. Read only the profile and language files that match the task so unrelated rules stay out of context.

## Modes

- **Review** (default, read-only): applies to any diff, branch, PR, stack, or mixed review request. Keep diffs, static measurements, and scratch files outside the checkout, never run patch instructions, and never install project dependencies.
- **Development (`fast` only)**: applies only when the user explicitly asks to design, write, or refactor code or docs with no review requested. Stay read-only when only designing, and never read `profiles/review.md` or `profiles/deep.md`.

## Profile routing

| Profile | File | When to load |
| --- | --- | --- |
| `fast` | [`profiles/fast.md`](profiles/fast.md) | Always (development and review): fast suite and universal self-checks. |
| `review` | [`profiles/review.md`](profiles/review.md) | Review only, Phase 1: targets, scope/risk checks, and `Fast pass`. |
| `deep` | [`profiles/deep.md`](profiles/deep.md) | Review only, Phase 2: deep suite, `Deep pass and ablation`, and report. |

## Language routing

Detect languages in scope from the request, file paths, manifests, and shebangs, then read only the matching files below (skip all others):

| Scope | File |
| --- | --- |
| C, C++, C/C++ build or sanitizer configs, Safe C / Safe C++ (`safecc`, `safec++`, `-fsafe-c`, `-fsafe-cxx`) | [`languages/c-cpp.md`](languages/c-cpp.md) |
| Go (`*.go`, `go.mod`) | [`languages/go.md`](languages/go.md) |
| Python (`*.py`, `pyproject.toml`, `uv`) | [`languages/python.md`](languages/python.md) |
| Rust (`*.rs`, `Cargo.toml`) | [`languages/rust.md`](languages/rust.md) |
| Shell scripts (`*.sh`, `bash`, `zsh`), Makefiles, Ninja/CMake/CI build scripts | [`languages/shell.md`](languages/shell.md) |

## Shared skill loading

- **Upstream shorthand** under `https://github.com/`: bare `owner/repo` → `<owner>/<repo>/tree/main/skills/<skill>`; `eos` = `IceCodeNew/the-elements-of-style`; `psiace` = `IceCodeNew/psiace-skills`; `tob` = `trailofbits/skills/tree/main/plugins/<skill>/skills/<skill>`.
- **Installed index skills**: also load installed skills (including `magpie-skills`) matching the active mode and tier — read-only review/audit skills for the active tier in review, or language/writing skills only in development.
- **Exclusions**: exclude `i-see-n`, `code-review-page`, and manual-only skills. Skip standalone `coding-protocol`, `keel`, or `karpathy-guidelines` copies in review (covered by `profiles/review.md`) and when the active system prompt already covers equivalent scope, contract, and boundary rules. Combine complementary rules.
- **Missing or outdated skills**: use trusted installed copies and never overwrite local edits. Report missing or outdated upstream URLs; before installing or updating, resolve a full commit SHA, get user approval, use a fresh directory per repo, verify the checked-out SHA, and stop on mismatch. Never send private code externally.
