---
name: i-see-n
description: "Find defects read-only. Use when reviewing files/diffs/branches/PRs/stacks or designing, writing, fixing or refactoring code/docs, including Safe C/C++. Not for HTML walkthroughs (code-review-page)."
when_to_use: "i-see-n, fast 套件, 设计代码, 开发代码, 修复代码, 修 bug, 重构代码, 写文档, 代码评审, 评审 PR, 看看 diff, 审查分支, 堆叠 PR 评审, 消融实验, safecc, safec++, Safe C, Safe C++, code review, review PR, fast profile, fix bug, ablation"
dispatch_intent: "Route reviews and development"
---

Load [fast](profiles/fast.md) throughout from the specified skill checkout.

- Review: read and run [Phase 1](profiles/review.md), then [Phase 2](profiles/deep.md) unless fast-only. Read-only: no checkout changes, patching, installs or untrusted builds/execution. Scratch outside; if fetch/temp forbidden use local objects in memory. Finish review before fast development for explicitly approved fixes.
- Development: fast only; add [code](profiles/code.md) unless docs-only. Design read-only.
- Review loop: record `findings`, `checks_run`, `verification_gaps`, `open_items`, and `cleanup_status`. A repair, commit, generated artifact, or remote change invalidates affected prior review evidence; rerun the affected review path and finish with an independent final review. A subagent's “no findings” report, a green local test, or a previous clean review is evidence, not a completion decision.
- Triage: separate code defects, environment failures, missing evidence, and out-of-scope findings. Review mode remains read-only; switch explicitly to development/fix mode with a file scope before applying an authorized repair. Record out-of-scope items without expanding the change. Do not call a required check passed when it is skipped, cancelled, stale, or blocked.
- Completion states: use `observed_pass`, `observed_fail`, `blocked`, `not_run`, and `not_applicable` for checks and open items. Missing required evidence or a nonempty blocking item prevents a complete-pass conclusion. Local execution does not make PR or remote checks inapplicable: if a PR or remote delivery target exists, read its metadata and required checks; use `blocked` or `not_run` when evidence is unavailable. Use `not_applicable` only when no PR or remote delivery target exists, and bind local results to the base SHA, working-tree state, and local checks.
- Independent final review: use a fresh session or reviewer context that does not read prior findings before its first pass. Record `reviewer_id`, `review_session`, `base_sha`, and `head_sha`. A same-context repeat is a `recheck`, not an independent final review.
- Delivery closure: before completion, reread the last diff, required checks when a PR exists, remote state when a remote delivery exists, workspace state, cleanup result, and the user's original requirements. Keep source branches and worktrees for open PRs; synchronize the target branch only after confirmed merge.

Except docs-only, match changes, traced paths, shebangs or explicit requests only. Project rules override module defaults per item in both modes:

- [c-cpp](languages/c-cpp.md): C/C++ sources/builds/sanitizers, Safe C/C++
- [go](languages/go.md): Go/go.mod
- [python](languages/python.md): Python/pyproject.toml/uv
- [rust](languages/rust.md): Rust/Cargo.toml
- [shell](languages/shell.md): sh/bash/zsh/Make/Ninja/CMake/CI scripts
- [typescript](languages/typescript.md): TS/JS/TSX/JSX/Node/frontend/package.json

Load relevant skills for this phase. Skip self, code-review-page, manual-only skills and duplicate guidance.
GitHub owner/repo/tree/main/skills/SKILL: eos=IceCodeNew/the-elements-of-style, psiace=IceCodeNew/psiace-skills; tob=trailofbits/skills/tree/main/plugins/SKILL/skills/SKILL.
Prefer trusted local copies; preserve edits; keep private code local. Report missing URLs/skips; continue. Installs/updates in writable development only: approval, fresh external directory, pin/verify version (skills: clone at full SHA).
