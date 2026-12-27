---
name: code-review-page
description: "Composes i-see-n and review-walkthrough into a two-phase interactive HTML review walkthrough with Chinese explanations, English PR comments, project context, and verification steps. Use whenever reviewing a branch, PR, or stack as an HTML page. Not for chat-only reviews (use i-see-n)."
when_to_use: "评审页面, 代码评审页, PR 评审页, review 页面, 堆叠 PR 评审页, review page, code review page, HTML review page, review walkthrough"
dispatch_intent: "Two-phase interactive HTML review walkthrough composing i-see-n and review-walkthrough"
---

# Code review page

Read installed [review-walkthrough](https://github.com/trailofbits/skills/tree/main/plugins/review-walkthrough/skills/review-walkthrough) `SKILL.md` and [i-see-n](https://github.com/IceCodeNew/skills/tree/master/i-see-n) `SKILL.md` plus routed modules. Combine `i-see-n` rules with `review-walkthrough` capture, validation, `pr_meta` gating, and unchanged renderer/template; write outputs to new paths in a private temp dir outside the checkout. If `review-walkthrough` is missing, report the blocker (do not build a substitute); if `i-see-n` is missing, report its URL, get approval before installing/updating, and do not skip its checks.

## Rules

- **Languages**: Chinese for chat reports and page/step titles and explanations (keep identifiers, commands, paths, errors, certainty, standard terms); English for finding titles and bodies as standalone GitHub PR comments; leave diff, schema values, and UI labels untouched and do not run generated `gh api` commands.
- **Pages**: without PR metadata, name output after branch/commit (`pr_meta: null`). Render one page per PR for stacks/parallel PRs, anchoring cross-PR interactions to the responsible PR.
- **Context & verification** (Phase 1, edit existing step explanations before rendering, preserving findings/anchors; omit generic setup/history/secrets): in the first relevant step, orient the reader (what changed, why it matters, where to look), state affected behavior, governing contract path, reading order (`entry → contract → effect`), and affected consumers/migrations/CI (use read-only `code-explorer` at the captured head for hard multi-caller paths, else trace directly and verify refs). Per behavior, derive cwd, prerequisites, command, source, and success signal from scripts/tests/CI (or static check/missing evidence), reusing checks across steps; separate suggested checks from observed results at that revision, note green CI covers only its jobs, note blockers, and assume read-only access.

## Two-phase delivery

1. **Phase 1**: run `i-see-n` **Fast pass** (`profiles/fast.md`, `profiles/code.md` for code, `profiles/review.md`, matched `languages/`), place complexity/LOC deltas in steps, anchor findings via `review-walkthrough`, add context/verification, and render. Report in Chinese before Phase 2: path, revision range, export status, applied skills/scope, missing checks, and pending `deep` audits.
2. **Phase 2**: if `deep` audits or ablation remain, continue without waiting — run `i-see-n` **Deep pass and ablation** (`profiles/deep.md`), reconcile, render to a **new** file so Phase 1 stays intact, and report new path, revised findings, checks run/skipped, and cleanup.
