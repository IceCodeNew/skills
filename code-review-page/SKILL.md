---
name: code-review-page
description: "Composes i-see-n and review-walkthrough into a two-phase interactive HTML review walkthrough with Chinese explanations, English PR comments, project context, and verification steps. Use whenever reviewing a branch, PR, or stack as an HTML page. Not for chat-only reviews (use i-see-n)."
when_to_use: "评审页面, 代码评审页, PR 评审页, review 页面, 堆叠 PR 评审页, review page, code review page, HTML review page, review walkthrough"
dispatch_intent: "Two-phase interactive HTML review walkthrough composing i-see-n and review-walkthrough"
---

# Code review page

Read installed [review-walkthrough](https://github.com/trailofbits/skills/tree/main/plugins/review-walkthrough/skills/review-walkthrough) `SKILL.md` and [i-see-n](https://github.com/IceCodeNew/skills/tree/master/i-see-n) `SKILL.md` plus routed modules. Combine `i-see-n`'s rules with `review-walkthrough`'s capture, validation, `pr_meta` gating, and unchanged renderer/template; write outputs to new paths in a private temp dir outside the checkout. If `review-walkthrough` is missing, report the blocker (do not build a substitute); if `i-see-n` is missing, report its URL and get approval before installing.

## Rules

- **Languages**: Chinese for chat reports and page/step titles and explanations (keep identifiers, commands, paths, errors, certainty, and standard terms); English for standalone GitHub PR comments; leave original diff, schema values, and UI labels untouched and do not run generated `gh api` commands.
- **Pages**: without PR metadata, name output after branch/commit (`pr_meta: null`). Render one page per PR for stacks/parallel PRs, anchoring cross-PR interactions to the responsible PR.
- **Context & verification** (Phase 1, edit only existing step explanations before rendering, preserving findings/anchors; omit generic setup/history/secrets): state affected behavior, governing contract path, reading order (`entry → contract → effect`), and affected consumers/migrations/CI (use read-only `code-explorer` for hard multi-caller paths and verify refs). Per behavior, derive cwd, prerequisites, command, source, and success signal from scripts/tests/CI (or give a static check/missing evidence); separate suggested checks from observed results, note blockers, and assume read-only access.

## Two-phase delivery

1. **Phase 1**: run `i-see-n` **Fast pass** (`profiles/fast.md`, `profiles/review.md`, matched `languages/`), place complexity/LOC deltas in steps, anchor findings via `review-walkthrough`, add context/verification, render, and report in Chinese (path, revision range, export status, applied skills/scope, missing checks, pending `deep` audits).
2. **Phase 2**: if `deep` audits or ablation remain, continue without waiting — run `i-see-n` **Deep pass and ablation** (`profiles/deep.md`), reconcile, render to a **new** file so Phase 1 stays intact, and report new path, revised findings, checks run/skipped, and cleanup.
