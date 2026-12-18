---
name: code-review-page
description: "Composes code-review and review-walkthrough into a two-phase interactive HTML walkthrough with Chinese explanations, English PR comments, project context and verification steps. Use when reviewing a branch, PR or stack as an interactive HTML page. Not for chat-only reviews (use code-review)."
when_to_use: "评审页面, 代码评审页, PR 评审页, 做个 review 页面, 生成评审页, 堆叠 PR 评审页, review page, code review page, HTML review page, review walkthrough, interactive code review"
dispatch_intent: "Two-phase interactive HTML review walkthrough with Chinese explanations, project context, verification steps and English GitHub PR comments"
---

# Code review page

Read installed [review-walkthrough](https://github.com/trailofbits/skills/tree/main/plugins/review-walkthrough/skills/review-walkthrough) `SKILL.md` and [code-review](https://github.com/IceCodeNew/skills/tree/master/code-review) `SKILL.md` in full. Apply `code-review` for review methodology and `review-walkthrough` for diff capture, validation and rendering (bundled renderer and template unchanged). Keep the checkout read-only and write each output to a new path in a private temporary directory outside the checkout.

- If `review-walkthrough` is unavailable, report the blocker instead of writing a substitute renderer.
- If `code-review` is unavailable, provide its upstream URL and get approval before installing or updating; never silently skip its checks.

## Language and export

- **Chinese**: conversation, reports, page title, step titles and explanations — natural, precise prose stating what changed, why it matters and where to look, preserving identifiers, commands, paths, error messages, claim certainty and established technical terms.
- **English**: finding titles and bodies, written to stand alone as GitHub PR comments.
- **Unchanged**: original diff, schema values and UI labels. Let the user pick comments to export; never execute the generated `gh api` command.

## Page targets

Follow `code-review`'s target resolution, stack ancestry, parallel integration and pre-delivery freshness checks:

- **Local branch**: follow `review-walkthrough` base selection; without matching PR metadata, set `pr_meta: null`, name the output after the branch or commit and explain why export is unavailable.
- **PRs / stacks / parallel PRs**: render one page per PR, enable export (`pr_meta`) only when captured base and head match that PR, and anchor cross-PR interactions to the responsible PR naming the other PR.

## Project context and verification

In phase 1, after verifying findings and before rendering, edit only existing step explanations (keep verified findings and anchors intact). Reuse captured sources to orient unfamiliar reviewers; omit generic setup advice, personal session history, local details and secrets.

- **Orientation**: in the first relevant step, explain the affected behavior and governing project rule or contract, citing its path (one sentence suffices for local edits).
- **Cross-module and contract changes**: give a reading order from entry point through changed contract to observable effect, and note affected consumers, migrations or CI jobs. For hard multi-caller paths, use an available `code-explorer` read-only at the captured head and verify its references yourself; otherwise trace directly.
- **Verification**: for each distinct behavior (reusing checks across steps where possible), derive working directory, prerequisites and command from scripts, tests or CI at that revision, cite the source and state an observable success signal. If unsupported, give a static check or name missing evidence. Distinguish suggested checks from observed results, name blockers, note a green CI run covers only the jobs it ran, and treat these instructions as granting no execution permission.

## Two-phase delivery

1. **Phase 1**: run `code-review`'s **Fast pass** on the captured diff and surrounding code. Place each changed function's complexity/LOC delta in its relevant walkthrough step, anchor verified findings via `review-walkthrough`, and add project context and verification notes to step explanations. Run the upstream renderer and report in Chinese — page path, revision range, export status, applied skills and scope, missing checks and pending `deep` audits — before starting long workflows.
2. **Phase 2**: continue without waiting for a reply whenever `deep` audits or ablation verification remain. Run `code-review`'s **Deep pass and ablation**, reconcile both phases, and render the complete review to a **new** file so the phase 1 page and any draft comments stay intact. Report the new path, new/revised findings, checks run/skipped and remaining cleanup (without phase 2 work, phase 1 is final).
