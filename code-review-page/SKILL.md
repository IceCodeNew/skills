---
name: code-review-page
description: "Extends the review-walkthrough skill for pull request review: one HTML walkthrough per pull request, including stacked ones, with findings that export as English pull request comments. Runs the review skills matching each changed file's language and kind in two phases, ablates unneeded abstractions, measures complexity, and talks to the user in Chinese on a Chinese page interface. Use when a pull request review should be delivered as an interactive HTML walkthrough. Not for chat-only reviews."
when_to_use: "评审页面, 代码评审页, PR 评审页, 中文代码评审, 做个 review 页面, 多个 PR 一起评审, 堆叠 PR 评审, 按语言评审, 消融实验, 去掉多余抽象, 复杂度热点, 可维护性评审, review page, code review page, HTML review page, review walkthrough, stacked PR review, multiple PR review, language-aware review, ablation, unnecessary abstraction, complexity hotspots, maintainability review"
dispatch_intent: "PR review delivered as an interactive HTML walkthrough, stacked or multi-PR review, language- and file-specific review skills run automatically, ablation of unneeded abstractions, complexity and maintainability evidence, review comments exported to GitHub"
---

# Code review page

This skill wraps the `review-walkthrough` skill. `review-walkthrough` captures
the patch, groups it into steps, writes explanations and findings, validates the
result, and renders a page whose findings the user can turn into pull request
comments. This skill adds review of several or stacked pull requests, the review
skills that match the changed files, ablation of unneeded abstractions, measured
complexity evidence, and Chinese for the conversation, the walkthrough text, and
the page interface. It delivers the review in two phases, so the user reads the
first results while the long-running reviews continue.

Where this file is silent, `review-walkthrough` governs. Where they differ, this
file governs.

## Load review-walkthrough

Find the `review-walkthrough` directory among the installed skills, for example
`~/.claude/skills/review-walkthrough` or `~/.codex/skills/review-walkthrough`.
If it is missing, install it from
<https://github.com/trailofbits/skills/tree/main/plugins/review-walkthrough/skills/review-walkthrough>
as described under [Install the skills](#install-the-skills). Read its
`SKILL.md` in full before starting.

## Languages

Talk to the user in Chinese: questions, progress notes, and the reports.
Write the walkthrough `title`, each step's `message`, and the explanations in
Chinese, following `writing-tech` and `writing-zh`. Write each finding's
`title` and `body` in English, following `writing-tech` and `writing-en`: the
page exports findings verbatim as pull request comments, and pull request
comments are written in English. `review-walkthrough` sizes an explanation at
50–150 English words; the Chinese equivalent is roughly 100–300 characters.

Compose the Chinese text directly instead of translating an English draft, and
meet three standards:

- **Faithful.** Keep identifiers, paths, commands, configuration keys, error
  messages, and API names exactly as they appear in the code, inside `<code>`.
  Keep the severity, certainty, and scope of every claim: "may race" does not
  become "races".
- **Fluent.** Follow Chinese sentence order instead of English clause order.
  Use the established Chinese term where one exists, such as 竞态条件, 幂等,
  回归 or 向后兼容, and keep the English term where none does, such as ETag or
  CORS. Do not coin terms.
- **Concise.** Use plain technical prose and drop openers that state no fact.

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

## Review skills

Every review applies the skills marked "Always". The others apply when the
patch contains what their row describes. Detect languages from file
extensions, from manifests such as `pyproject.toml`, `go.mod`, `Cargo.toml`
and `package.json`, and from the shebang of scripts without an extension.

Phase 1 skills read the code and apply their rules. Phase 2 skills run their own
multi-stage workflow: they spawn agents, run collectors or scanners, or follow
code into other repositories.

| Skill | When | Phase | Upstream |
|---|---|---|---|
| `testing-discipline` | Always. Check that each requirement the change implements has an intent test, that each bug fix has a regression test, and that new and changed tests follow the skill; report missing tests against the business code they should cover | 1 | <https://github.com/IceCodeNew/skills/tree/master/testing-discipline> |
| `writing-tech` | Always, for technical text in the patch (documentation, comments, commit messages, error, log, CLI and UI text) and for the walkthrough's own text | 1 | <https://github.com/IceCodeNew/the-elements-of-style/tree/main/skills/writing-tech> |
| `writing-en` | Always, for the English findings, and for English text in the patch | 1 | <https://github.com/IceCodeNew/the-elements-of-style/tree/main/skills/writing-en> |
| `writing-zh` | Always, for the Chinese walkthrough text, and for Chinese text in the patch | 1 | <https://github.com/IceCodeNew/the-elements-of-style/tree/main/skills/writing-zh> |
| `writing-ja` | Japanese text in the patch | 1 | <https://github.com/IceCodeNew/the-elements-of-style/tree/main/skills/writing-ja> |
| `writing-personal` | Blog posts, essays, newsletters or other personal text in the patch, in place of `writing-tech` for that text | 1 | <https://github.com/IceCodeNew/the-elements-of-style/tree/main/skills/writing-personal> |
| `ux-writing` | Error messages, help text, CLI or UI text, user documentation | 1 | <https://github.com/scarletkc/agents/tree/main/skills/ux-writing> |
| `better-readme` | README files | 1 | <https://github.com/tommy0103/better-readme-skill/tree/main/skills/better-readme> |
| `friendly-python` | Python | 1 | <https://github.com/PsiACE/skills/tree/main/skills/friendly-python> |
| `piglet` | Python | 1 | <https://github.com/PsiACE/skills/tree/main/skills/piglet> |
| `pydantic` | Python that defines or validates Pydantic models | 1 | <https://github.com/pydantic/skills/tree/main/skills/pydantic> |
| `modern-python` | `pyproject.toml` or Python tooling configuration | 1 | <https://github.com/trailofbits/skills/tree/main/plugins/modern-python/skills/modern-python> |
| `modular-go` | Go | 1 | <https://github.com/PsiACE/skills/tree/main/skills/modular-go> |
| `use-modern-go` | Go | 1 | <https://github.com/JetBrains/go-modern-guidelines/tree/main/plugin/skills/use-modern-go> |
| `fast-rust` | Rust | 1 | <https://github.com/PsiACE/skills/tree/main/skills/fast-rust> |
| `reclaim-code-entropy` | Production code, in audit mode | 1 | <https://github.com/Yevanchen/reclaim-code-entropy/tree/main/skills/reclaim-code-entropy> |
| `sharp-edges` | Public APIs, configuration schemas, authentication or cryptography | 2 | <https://github.com/trailofbits/skills/tree/main/plugins/sharp-edges/skills/sharp-edges> |
| `differential-review` | Code that handles untrusted input, authentication, authorization or secrets | 2 | <https://github.com/trailofbits/skills/tree/main/plugins/differential-review/skills/differential-review> |
| `rust-review` | Rust that touches `unsafe`, FFI, concurrency, or panics on untrusted input | 2 | <https://github.com/trailofbits/skills/tree/main/plugins/rust-review/skills/rust-review> |
| `supply-chain-risk-auditor` | Dependency manifests or lockfiles | 2 | <https://github.com/trailofbits/skills/tree/main/plugins/supply-chain-risk-auditor/skills/supply-chain-risk-auditor> |
| `agentic-actions-auditor` | GitHub Actions workflows that run an AI agent | 2 | <https://github.com/trailofbits/skills/tree/main/plugins/agentic-actions-auditor/skills/agentic-actions-auditor> |

Also select any other installed skill whose description says it reviews a
language, framework, or file type present in the patch, and place it in a phase
by the same rule. Do not select a skill whose frontmatter sets
`disable-model-invocation: true`, apart from `review-walkthrough` itself: the
user runs those explicitly.

### Install the skills

Find skills through the agent's skill listing or skill index; the
`magpie-skills` index gives the path of each skill's `SKILL.md`.

- When a selected skill is missing, install the version on its upstream default
  branch before using it. A path under `plugins/` belongs to a plugin: when the
  agent supports plugins, install the plugin, because the skill may call the
  plugin's agents. Otherwise copy the skill directory into the agent's skill
  directory:
  ```bash
  git clone --depth 1 --filter=blob:none --sparse https://github.com/<owner>/<repo> /tmp/skill-src
  git -C /tmp/skill-src sparse-checkout set <path>
  cp -R /tmp/skill-src/<path> ~/.claude/skills/<name>
  ```
- When an installed `SKILL.md` differs from the upstream default branch, use the
  installed copy, which may carry the user's edits, and list the skill with its
  upstream URL in the report so the user can update it.
- Install or update the tools a skill itself calls, outside the checkout, as the
  skill describes; for example, `use-modern-go` installs the Modern Go
  Guidelines CLI on first use. When that fails, find the cause and fix it
  instead of skipping the skill. The project's own dependencies stay
  uninstalled.

### Apply the skills

Apply each selected skill under `review-walkthrough`'s constraints:

- Read its `SKILL.md` and the references it points to for the languages in the
  patch.
- Skip any step that builds the project, installs its dependencies, runs its
  tests, edits the checkout, or posts to GitHub. Record the steps skipped.
- Turn each of its findings into a walkthrough finding: anchored to a line in
  the displayed diff, or unanchored when the evidence lies outside it, and
  written in English. Map the skill's own severity or confidence scale to
  `high`, `medium` or `low` by impact. Do not produce the skill's own report
  format; if a skill must write files, write them outside the checkout.
- Merge findings that several skills report about the same lines into one.

When the agent supports subagents, run each skill's pass as a subagent. Give it
the patch path, the base and head commits, the files it covers, the skill's
`SKILL.md` path, and the constraints above, and have it return findings as JSON
objects with `file`, `line`, `side`, optional `end_line`, `severity`, `title`
and `body`.

## Measure complexity

Measure the changed files at the merge base and at the head with static
analyzers that are already installed, such as `rust-code-analysis-cli`,
`radon cc`, `lizard`, or the project's own ESLint with the `complexity` rule.
These read source without building it. Skip any tool that needs the project
built or its dependencies installed, and record which languages remain
unmeasured.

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

## Ablate abstractions

Run an ablation on every abstraction the change adds or extends: an interface,
base class, wrapper, layer, factory, registry, generic parameter, configuration
option, flag, or a parameter that every caller passes the same value.

1. Remove the abstraction and write the direct code that replaces it: inline
   the single implementation, call the wrapped function directly, or fix the
   constant value.
2. Search the head commit for what the removal loses: callers that need a
   second implementation or value, behavior, and tests that fail for a reason
   other than the removed abstraction itself.
3. Keep the abstraction when an external contract, a documented extension
   point, or a second implementation in the patch requires it.
4. Otherwise report a finding that names the abstraction, shows the direct
   replacement, and lists the evidence: the callers, implementations, and values
   found.

## Two phases

**Phase 1.** Capture each patch, apply the phase 1 skills, measure complexity,
review maintainability, and run the ablations from the code. Render
`/tmp/review-<slug>/pr-<N>.html` and report phase 1 to the user. Do not wait
for a reply before phase 2.

**Phase 2.** When phase 2 skills match, start them right after the capture if
the agent can run subagents in the background; otherwise start them after the
phase 1 report. Also verify the ablations behind `high` and `medium` findings:
in a temporary worktree outside the checkout at the head commit, apply the
removal and run the project's type checker or the narrowest tests that cover
it. Use only the toolchains and package caches already present; when a check
needs more, skip it and keep the finding as reasoned from the code. Add the
commands and their results to the finding body, and remove the worktree
afterwards.

Merge the phase 2 findings into the phase 1 walkthrough data, update or drop
the ablation findings that the verification changed, and render the result to
`/tmp/review-<slug>/pr-<N>-full.html`. A new file leaves the phase 1 page the
user may have open, with any comments drafted in it, intact.

## Render with Chinese interface labels

Render with this skill's `scripts/render_zh.py` in place of the
`review-walkthrough` renderer command. It runs the same validation and
rendering through that renderer, after replacing the whole interface strings of
the page template with Chinese ones. Labels assembled from variables, such as
the step number, line ranges and severity, and the format of exported comments
stay as `review-walkthrough` writes them.

```bash
uv run --no-project <this-skill>/scripts/render_zh.py \
  --walkthrough-dir <review-walkthrough> \
  --input /tmp/review-<slug>/pr-<N>.json \
  --diff /tmp/review-<slug>/pr-<N>.patch \
  --output /tmp/review-<slug>/pr-<N>.html
```

Fix input errors it reports exactly as `review-walkthrough` describes. When the
installed template no longer contains a string the script translates, the
script leaves that label in English and names it on standard error; mention
those labels in the report.

## Deliver

Report in Chinese after each phase.

After phase 1:

1. The walkthrough path for each pull request, opened as `review-walkthrough`
   describes, and whether its comment export is available. When it is not, say
   why.
2. The skills applied and the files each one covered; the skills installed for
   this review; the installed skills that differ from upstream, with their
   upstream URLs; the steps skipped under the read-only constraints; and the
   languages with no matching skill.
3. The phase 2 skills and ablation checks still running.

After phase 2:

1. The full walkthrough path for each pull request.
2. The findings phase 2 added, and the ablation findings its verification
   confirmed, changed or dropped, with the commands run.
3. The evidence: base and head commit IDs for each pull request, the commands
   run, and the languages left unmeasured. Name only tools that actually ran.
4. The temporary files, with a cleanup command such as
   `git worktree remove /tmp/review-<slug>/ws`.
