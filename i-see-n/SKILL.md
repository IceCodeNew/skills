---
name: i-see-n
description: "Routes read-only reviews and fast development. Use when reviewing files, diffs, branches, PRs or stacks, designing, writing, fixing or refactoring code or docs, including Safe C/C++ ports and compiler fixes. Not for HTML walkthroughs (code-review-page)."
when_to_use: "i-see-n, fast 套件, 设计代码, 开发代码, 修复代码, 修 bug, 重构代码, 写文档, 代码评审, 评审 PR, 看看 diff, 审查分支, 堆叠 PR 评审, 消融实验, safecc, safec++, Safe C, Safe C++, code review, review PR, fast profile, fix bug, ablation"
dispatch_intent: "Route review or fast development by language"
---

Always load [fast](profiles/fast.md). Use the requested checkout exclusively.

- Default review: [Phase 1](profiles/review.md), then [Phase 2](profiles/deep.md) unless fast-only. Read-only: no checkout changes, patching, installs or untrusted builds/execution. Scratch outside; if fetch/temp forbidden use local objects in memory. Finish review before fast development for explicitly approved fixes.
- Development: fast only; add [code](profiles/code.md) unless docs-only. Design read-only.

Except docs-only, load by changed files, traced paths, shebang or request only:

- [c-cpp](languages/c-cpp.md): C/C++, Safe variants, builds/sanitizers
- [go](languages/go.md): Go/go.mod
- [python](languages/python.md): Python/pyproject.toml/uv
- [rust](languages/rust.md): Rust/Cargo.toml
- [shell](languages/shell.md): sh/bash/zsh/Make/Ninja/CMake/CI scripts
- [typescript](languages/typescript.md): TS/JS/TSX/JSX/Node/frontend/package.json

Load matching magpie-skills by phase except self, code-review-page, manual-only or redundant coding-protocol/keel/karpathy-guidelines.
GitHub owner/repo/tree/main/skills/SKILL: eos=IceCodeNew/the-elements-of-style, psiace=IceCodeNew/psiace-skills; tob=trailofbits/skills/tree/main/plugins/SKILL/skills/SKILL.
Prefer trusted local copies; preserve edits and privacy. Report missing URLs/skips; continue. Installs/updates in writable development only: approval, fresh external directory, pin/verify version (skills: clone at full SHA).
