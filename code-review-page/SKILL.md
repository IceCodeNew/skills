---
name: code-review-page
description: "Assembles code-review and review-walkthrough into an interactive HTML walkthrough with Chinese explanations, English PR comments, project context, verification steps and two-phase delivery. Use when reviewing a branch, a pull request or a stack of pull requests as an interactive HTML walkthrough. Not for chat-only reviews (use code-review)."
when_to_use: "评审页面, 代码评审页, PR 评审页, 中文代码评审页, 做个 review 页面, 生成评审页, 多个 PR 评审页, 堆叠 PR 评审页, review page, code review page, HTML review page, review walkthrough, interactive code review, stacked PR review page, multiple PR review page"
dispatch_intent: "Interactive HTML review walkthrough for a branch or pull requests with Chinese explanations, project context, verification steps, two-phase delivery and English GitHub review comments"
---

# Code review page

Read the installed [review-walkthrough](https://github.com/trailofbits/skills/tree/main/plugins/review-walkthrough/skills/review-walkthrough) `SKILL.md` and [code-review](https://github.com/IceCodeNew/skills/tree/master/code-review) `SKILL.md` in full. Follow `review-walkthrough`'s capture, validation and rendering instructions and `code-review`'s target resolution, review skill selection, risk checks, static measurements and ablation verification rules, with the page-specific additions below. Use `review-walkthrough`'s bundled renderer and template unchanged. Keep the checkout read-only and create each output at a new path in a private temporary directory outside the checkout.

If `review-walkthrough` is unavailable, report the blocker instead of writing a substitute renderer. If `code-review` is unavailable, give its upstream URL and obtain approval before installing or updating it; do not silently skip its review checks.

## Language

Use natural, precise Chinese for the conversation, reports, page title, step titles and explanations. State what changed, why it matters and where to look. Preserve identifiers, commands, paths, error messages and the certainty of each claim. Use established technical terms.

Write finding titles and bodies in English so they can stand alone as GitHub comments. Describe the trigger, consequence and proposed fix. Keep the original diff, schema values and interface labels unchanged. Let the user decide which comments to export. Never execute the generated command.

## Review targets

Follow `code-review`'s target resolution, ancestry and integration checks, and pre-delivery revision rechecks, with these page rules:

- For a local branch, follow `review-walkthrough`'s base selection rules. Without matching PR metadata, use `pr_meta: null`, name the output after the branch or commit and explain why comment export is unavailable.
- For single, stacked or parallel PRs, render one page per PR and enable comment export only when the captured commits match that PR. Anchor a cross-PR interaction to the responsible PR and name the other PR in the finding.

## Project context and verification

After verifying findings in phase 1, edit only the step explanations before rendering. Preserve the reviewed findings and their anchors. Reuse the captured sources to orient a reviewer unfamiliar with the change. In the first relevant step, explain the affected behavior and the project rule or contract that matters. Cite its path. For a local edit, one sentence can suffice. Keep this context in the existing walkthrough steps. Skip generic setup advice and personal session history.

When a change crosses module boundaries, give a reading order from entry point through the changed contract to the observable effect. For a difficult path with multiple plausible callers, use an available `code-explorer` for an independent read-only trace at the captured head. Verify its references yourself. Trace directly if unavailable. For API, schema or build changes, include the affected consumer, migration or CI job where relevant.

For each distinct behavior, show how a reviewer can check it. Reuse one check across steps when possible. Derive the working directory, prerequisites and command from scripts, tests or CI at that revision. Cite the source and describe an observable success signal. If a command is unsupported, give a concrete static check or identify the missing evidence. Distinguish suggested checks from observed results and name any blocker. A green CI run covers only the jobs it ran. These instructions grant no execution permissions. Keep local details and secrets out of the page.

## Phase 1: deliver the walkthrough

1. Run `code-review`'s **Fast pass** (`fast` skills, scope/boundary/risk checks, direct abstraction replacement, static complexity measurements and finding verification) on the captured diff and surrounding code. In the relevant walkthrough step, report each changed function's path, measured complexity, source lines and comparable deltas, marking additions and missing measurements explicitly.
2. Anchor verified findings using `review-walkthrough`'s upstream anchors, including the correct side for deletions. Keep distinct problems on the same line separate.
3. Add the project context and verification notes above to the step explanations without modifying verified findings or anchors.
4. Run the upstream renderer. Share the page path, revision range, export status, skills applied and scope, missing checks and any pending `deep` audits in Chinese. Deliver this page before starting long workflows.

## Phase 2: follow up on longer checks

Continue without waiting for a reply when `deep` audits or ablation verification remain. Run `code-review`'s **Deep pass and ablation verification**, keeping audits read-only and honoring its execution gate before running project code in a disposable worktree.

Reconcile both phases. Correct or withdraw findings contradicted by the evidence. Render the complete review to a new file so the first page and any draft comments stay intact. Report its path, new or revised findings, checks run and skipped, and any cleanup still needed. If there is no second-phase work, the first page is final.
