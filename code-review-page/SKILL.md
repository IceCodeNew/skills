---
name: code-review-page
description: "Composes code-review and review-walkthrough into a two-phase interactive HTML walkthrough with Chinese explanations, English PR comments, project context, and verification steps. Use when reviewing a branch, PR, or stack as an interactive HTML page. Not for chat-only reviews (use code-review)."
when_to_use: "评审页面, 代码评审页, PR 评审页, 做个 review 页面, 堆叠 PR 评审页, review page, code review page, HTML review page, review walkthrough"
dispatch_intent: "Two-phase interactive HTML walkthrough with Chinese explanations, project context, verification steps, and English PR comments"
---

# Code review page

Read installed [review-walkthrough](https://github.com/trailofbits/skills/tree/main/plugins/review-walkthrough/skills/review-walkthrough) `SKILL.md` and [code-review](https://github.com/IceCodeNew/skills/tree/master/code-review) `SKILL.md` in full. Combine `code-review`'s review rules with `review-walkthrough`'s capture, validation, and unchanged bundled renderer/template; write each output to a new path in a private temp dir outside the read-only checkout.

- Missing `review-walkthrough`: report the blocker; never write a substitute renderer.
- Missing `code-review`: report its upstream URL and get approval before installing/updating; never skip its checks.

## Language and export

- **Chinese**: conversation, reports, page/step titles, and explanations (what changed, why it matters, where to look; keep identifiers, commands, paths, error messages, claim certainty, and standard technical terms).
- **English**: finding titles and bodies as standalone GitHub PR comments.
- **Unchanged**: original diff, schema values, and UI labels. Let the user choose comments to export; never execute the generated `gh api` command.

## Page targets

Follow `code-review` for target resolution, stack ancestry, parallel integration, and freshness checks:

- **Local branch**: use `review-walkthrough` base selection; without matching PR metadata, set `pr_meta: null`, name output after the branch or commit, and explain why export is unavailable.
- **PRs / stacks / parallel**: render one page per PR, enable `pr_meta` export only when captured base and head match that PR, and anchor cross-PR interactions to the responsible PR naming the other.

## Project context and verification

In phase 1, after verifying findings and before rendering, edit only existing step explanations (preserve findings and anchors). Reuse captured sources; omit generic setup, session history, local details, and secrets.

- **Orientation**: in the first relevant step, explain affected behavior and the governing rule/contract with its path (one sentence suffices for local edits).
- **Cross-module & contracts**: give reading order (entry → changed contract → observable effect) and note affected consumers, migrations, or CI jobs. For hard multi-caller paths, run an available `code-explorer` read-only at the captured head and verify its references (else trace directly).
- **Verification**: per distinct behavior (reusing checks across steps), derive working directory, prerequisites, and command from scripts, tests, or CI at that revision, citing source and observable success signal; if unsupported, give a static check or name missing evidence. Distinguish suggested checks from observed results, name blockers, note green CI covers only its jobs, and assume no execution permission.

## Two-phase delivery

1. **Phase 1**: run `code-review`'s **Fast pass**, place each changed function's complexity/LOC delta in its relevant step, anchor verified findings via `review-walkthrough`, add project context/verification to step explanations, and render. Report in Chinese before phase 2: page path, revision range, export status, applied skills/scope, missing checks, and pending `deep` audits.
2. **Phase 2**: if `deep` audits or ablation verification remain, continue without waiting for a reply. Run `code-review`'s **Deep pass and ablation**, reconcile both phases, and render to a **new** file so the phase 1 page and draft comments stay intact. Report new path, new/revised findings, checks run/skipped, and remaining cleanup (otherwise phase 1 is final).
