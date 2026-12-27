---
name: code-review-page
description: "Composes i-see-n and review-walkthrough into a two-phase interactive HTML review walkthrough with Chinese explanations, English PR comments, project context, and verification steps. Use whenever reviewing a branch, PR, or stack as an HTML page. Not for chat-only reviews (use i-see-n)."
when_to_use: "评审页面, 代码评审页, PR 评审页, review 页面, 堆叠 PR 评审页, review page, code review page, HTML review page, review walkthrough"
dispatch_intent: "Two-phase interactive HTML review walkthrough composing i-see-n and review-walkthrough"
---

# Code review page

Read installed [review-walkthrough](https://github.com/trailofbits/skills/tree/main/plugins/review-walkthrough/skills/review-walkthrough) `SKILL.md` and [i-see-n](https://github.com/IceCodeNew/skills/tree/master/i-see-n) `SKILL.md` plus routed modules. Combine `i-see-n` review rules with `review-walkthrough` capture, validation, `pr_meta` gating, and its unchanged renderer and template. Write outputs to new paths in a private temporary directory outside the checkout.

- If `review-walkthrough` is missing, report the blocker and do not build a substitute.
- If `i-see-n` is missing, report its URL, get user approval before installing or updating, and do not skip its checks.

## Language and page rules

- **Languages**: use Chinese for chat reports, page titles, step titles, and explanations (keeping identifiers, commands, paths, errors, certainty labels, and standard terms). Use English for finding titles and bodies formatted as standalone GitHub PR comments. Leave the diff, schema values, and UI labels untouched, and do not execute generated `gh api` commands.
- **Pages**: without PR metadata, name the output after the branch or commit and set `pr_meta: null`. Render one page per PR for stacks or parallel PRs, anchoring cross-PR interactions to the responsible PR.

## Project context and verification

Edit existing Phase 1 step explanations before rendering while preserving findings and anchors; omit generic setup, commit history, and secrets:

- **Orientation**: in the first relevant step, orient the reader (what changed, why it matters, where to look), state the affected behavior, governing contract path, reading order (`entry → contract → effect`), and affected consumers, migrations, or CI.
- **Multi-caller tracing**: use read-only `code-explorer` at the captured head for hard multi-caller paths, or trace directly when straightforward; verify every cited reference.
- **Verification steps**: per changed behavior, derive working directory, prerequisites, command, source, and success signal from scripts, tests, or CI (or state the static check or missing evidence), reusing checks across steps. Separate suggested checks from observed results at that revision, note that green CI covers only its own jobs, note blockers, and assume read-only access.

## Two-phase delivery

1. **Phase 1**: run `i-see-n` **Fast pass** (`profiles/fast.md`, `profiles/code.md` for code, `profiles/review.md`, and matched `languages/`), place complexity and LOC deltas into relevant steps, anchor findings via `review-walkthrough`, add context and verification, and render. Report in Chinese before Phase 2 starts: file path, revision range, export status, applied skills and scope, missing checks, and pending `deep` audits.
2. **Phase 2**: if `deep` audits or ablation remain, continue without waiting. Run `i-see-n` **Deep pass and ablation** (`profiles/deep.md`), reconcile findings, render to a **new** file so Phase 1 stays intact, and report the new path, revised findings, checks run or skipped, and cleanup.
