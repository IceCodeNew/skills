---
name: code-review-page
description: "Extends review-walkthrough with Chinese explanations, English PR comments, language-specific reviews, complexity checks, and ablation of unnecessary abstractions. Use when reviewing a branch, PR, or PR stack as an interactive HTML walkthrough. Not for chat-only reviews."
when_to_use: "评审页面, 代码评审页, PR 评审页, 中文代码评审, 做个 review 页面, 多个 PR 一起评审, 堆叠 PR 评审, 按语言评审, 消融实验, 去掉多余抽象, 复杂度热点, 可维护性评审, review page, code review page, HTML review page, review walkthrough, stacked PR review, multiple PR review, language-aware review, ablation, unnecessary abstraction, complexity hotspots, maintainability review"
dispatch_intent: "HTML walkthrough for a branch or pull requests, language-specific reviews, ablation of unnecessary abstractions, complexity measurements, English GitHub review comments"
---

# Code review page

Follow the installed [review-walkthrough](https://github.com/trailofbits/skills/tree/main/plugins/review-walkthrough/skills/review-walkthrough) `SKILL.md` and renderer/template unchanged. Keep the checkout read-only; write outputs to a fresh path in a private temp dir outside the checkout.

## Language & targets

- **Chinese**: chat, reports, page/step titles, explanations (what changed, why, where to look); keep identifiers, commands, paths, errors, and claim certainty intact. **English**: standalone findings (trigger, consequence, fix); keep diffs, schema values, and UI labels unchanged; never run exported commands.
- **Targets**: local branch uses upstream base rules (`pr_meta: null`, note why export is off). For PRs, fetch each base/head without switching branches, inspect at verified head, render one page per PR, and enable export only on exact match. Verify stack ancestry (report divergence); for parallel PRs check integration in a disposable worktree without resolving conflicts, anchoring findings to the responsible PR and naming the other. Recheck base/head before delivery and recapture if moved.

## Review skills

Detect languages from paths, manifests, and shebangs; apply all matching skills below (incl. the 4 unconditional ones and installed reviewers via agent index / `magpie-skills`; exclude this wrapper and manual-only skills). Keep orchestrators (`rust-review`) in main chat; delegate independent checks within concurrency limits.

| Skills & upstream | When | P |
|---|---|---|
| [`testing-discipline`](https://github.com/IceCodeNew/skills/tree/master/testing-discipline) | Always (intent/regression coverage) | 1 |
| `writing-tech`, `writing-en`, `writing-zh`; `writing-ja`, `writing-personal` ([elements-of-style](https://github.com/IceCodeNew/the-elements-of-style/tree/main/skills)) | First 3 always (tech/EN/ZH); JA / personal (replaces `writing-tech`) | 1 |
| [`ux-writing`](https://github.com/scarletkc/agents/tree/main/skills/ux-writing), [`better-readme`](https://github.com/tommy0103/better-readme-skill/tree/main/skills/better-readme) | UI, CLI, docs / README | 1 |
| `friendly-python`, `piglet`, `modular-go`, `fast-rust` ([PsiACE/skills](https://github.com/PsiACE/skills/tree/main/skills)) | Python / Go / Rust | 1 |
| [`pydantic`](https://github.com/pydantic/skills/tree/main/skills/pydantic), [`use-modern-go`](https://github.com/JetBrains/go-modern-guidelines/tree/main/plugin/skills/use-modern-go), [`reclaim-code-entropy`](https://github.com/Yevanchen/reclaim-code-entropy/tree/main/skills/reclaim-code-entropy) | Pydantic / every Go change (run `list` for module Go version; install missing CLI outside checkout with approval) / prod code (audit) | 1 |
| `modern-python` (P1); `sharp-edges`, `differential-review`, `rust-review`, `supply-chain-risk-auditor`, `agentic-actions-auditor` (P2) ([trailofbits/skills](https://github.com/trailofbits/skills/tree/main/plugins), `<skill>/skills/<skill>`) | Python tooling; public API/schema/auth/crypto, untrusted input/auth/secrets, Rust `unsafe`/FFI/concurrency, manifests/lockfiles, AI GitHub Actions | 1–2 |

Use trusted installed copies only; never run patch instructions or overwrite local edits. For missing/outdated skills, report upstream URL, resolve full commit SHA, obtain approval, checkout in a fresh dir per repo, and stop on SHA mismatch. Stop if `review-walkthrough` is missing; report blocked checks and continue others. Never install project deps or send private code externally.

## Phase 1 & Phase 2

1. **Review**: apply phase 1 skills to diff + context; state concrete maintenance cost for maintainability findings.
2. **Abstraction check**: sketch a direct replacement per new/extended abstraction against head callers/contracts (behavior, ownership, errors, extension points); recommend removal only if behavior holds, else state what needs verification.
3. **Complexity**: measure changed functions at base and head with non-executing static tools (raw output outside checkout); report function, path, complexity, lines, deltas (high numbers alone are not findings).
4. **Findings**: verify against code; assign `high`/`medium`/`low` by impact independently of confidence; merge only duplicate causes with same remedy (keep distinct issues on one line separate); anchor deletions on the right side.
5. **Context & verification** (edit step explanations only, keeping verified findings/anchors): in the first relevant step cite affected behavior and governing rules/contracts (concise for local edits; no generic setup or session history). For cross-module changes give an entry-to-effect reading order (read-only `code-explorer` if available and verify refs, else trace directly) and note consumers/migrations/CI jobs. For each distinct behavior derive check commands, working dir, prerequisites, and success signals from scripts/tests/CI (or static checks if unsupported); separate suggested vs. observed results, note blockers (green CI covers only its jobs), grant no execution permission, and omit secrets/local details.
6. **Render & Phase 2**: render with upstream renderer and report path, revision range, export status, skills, missing checks, and pending phase 2 audits in Chinese. Continue automatically into read-only phase 2 audits and medium/high simplification checks (never build/run code just to review). Run ablation in a disposable worktree at head only with explicit execution approval OR a sandbox blocking credentials, network, and external writes (else static-only and label it); run the narrowest cached check before/after removing one abstraction, record outcomes (failing baseline/missing dep is inconclusive), remove worktree, reconcile, render to a new file keeping the first page intact, and report revisions, checks, and cleanup.
