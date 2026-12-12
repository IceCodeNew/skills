---
name: code-review-page
description: "Extends the review-walkthrough skill for pull request review: reviews one or several pull requests, including stacked ones, as HTML walkthroughs whose findings export as pull request comments, and adds measured complexity hotspots and maintainability findings. Use when a pull request review should be delivered as an interactive HTML walkthrough. Not for a review delivered only as chat text."
when_to_use: "评审页面, 代码评审页, PR 评审页, 做个 review 页面, 多个 PR 一起评审, 堆叠 PR 评审, 复杂度热点, 可维护性评审, review page, code review page, HTML review page, review walkthrough, stacked PR review, multiple PR review, complexity hotspots, maintainability review"
dispatch_intent: "PR review delivered as an interactive HTML walkthrough, stacked or multi-PR review, complexity and maintainability evidence, review comments exported to GitHub"
---

# Code review page

This skill wraps the `review-walkthrough` skill. `review-walkthrough` captures
the patch, groups it into steps, writes explanations and findings, validates the
result, and renders a page whose findings the user can turn into pull request
comments. This skill adds review of several or stacked pull requests, measured
complexity evidence, and maintainability as a finding category.

Where this file is silent, `review-walkthrough` governs. Where they differ, this
file governs.

## Load review-walkthrough

Find the `review-walkthrough` directory among the installed skills, for example
`~/.claude/skills/review-walkthrough` or `~/.codex/skills/review-walkthrough`.
Read its `SKILL.md` in full before starting. If the skill is not installed, stop
and tell the user; do not build a page another way.

## One walkthrough per pull request

Comment export works only when a page's `pr_meta` matches one pull request's
base and head. Render one walkthrough for each pull request under review.

For a pull request that is not checked out, fetch it and use its head commit in
place of `HEAD` when capturing the patch; do not switch the user's branch:

```bash
git fetch origin <base-branch> "pull/<N>/head"
gh pr view <N> --json baseRefName,headRefOid,state,title
```

Capture against the pull request's own base branch. In a stack, that base is
the branch of the pull request below, so each page shows only that layer's
change. Confirm with `git merge-base --is-ancestor` that each head contains the
head below it, and read the top of the stack when a finding depends on a later
layer.

For several pull requests against the same base, also merge their heads in a
temporary worktree outside the checkout to find conflicts and interactions:

```bash
git worktree add --detach /tmp/review-<slug>/ws origin/<base-branch>
git -C /tmp/review-<slug>/ws merge --no-edit <head-1> <head-2>
```

Report a merge conflict to the user. Place a finding about an interaction in the
walkthrough of the pull request whose lines it anchors to, and name the other
pull request in its body.

When any base or head moves before delivery, fetch again and recapture the
affected patches, metrics and worktree. Never reuse a patch or a measurement
taken at another commit.

## Measure complexity

Measure the changed files at the merge base and at the head with static
analyzers that are already installed, such as `rust-code-analysis-cli`,
`radon cc`, `lizard`, or the project's own ESLint with the `complexity` rule.
These read source without building it. Skip any tool that needs the project
built or its dependencies installed, which `review-walkthrough` forbids, and
record which languages remain unmeasured.

Keep the raw output outside the checkout. Every number on the page comes from
that output; never estimate one.

Add a hotspot table to the explanation of each step whose files contain a
function the change added or made more complex. Columns: function, file,
cyclomatic complexity, cognitive complexity when the tool reports it, SLOC, and
the delta against the merge base.

## Review maintainability

Besides the categories `review-walkthrough` lists, report maintainability
problems the code supports: one change that requires edits in several unrelated
places, one fact kept in two representations that can drift apart, or behavior
that a standard library, schema, or generator already provides maintained by
hand. A finding names the concrete cost, such as the edits the next change of a
given kind will require. A long function or a high complexity number alone is
not a finding.

## Deliver

Report, in this order:

1. The walkthrough path for each pull request, opened as `review-walkthrough`
   describes, and whether its comment export is available. When it is not, say
   why.
2. The evidence: base and head commit IDs for each pull request, the commands
   run, and the languages left unmeasured. Name only tools that actually ran.
3. The temporary files, with a cleanup command such as
   `git worktree remove /tmp/review-<slug>/ws`.
