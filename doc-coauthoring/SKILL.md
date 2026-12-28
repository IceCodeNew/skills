---
name: doc-coauthoring
description: "Guides four-stage collaborative authoring of technical specs, RFCs, PRDs, design docs, ADRs, and architecture proposals from local context through section drafting, blind-reader testing, and in-place polish. Use whenever drafting or co-authoring a substantial technical or decision document with the user. Not for one-shot prose polish (use write or writing-tech), READMEs (use better-readme), or code reviews (use i-see-n)."
when_to_use: "doc-coauthoring, co-author a doc, technical spec, RFC, PRD, design doc, decision doc, ADR, architecture proposal, 协作写文档, 起草技术方案, 设计文档, 架构文档, 决策文档, 需求文档"
dispatch_intent: "Four-stage collaborative authoring of technical specs, PRDs, RFCs, ADRs, and decision docs"
---

# Doc co-authoring

Co-author substantial documents in four stages so structure settles before prose and blind readers expose hidden assumptions.

## Writing skill composition

- Load installed `writing-tech` plus the matching language skill (`writing-en`, `writing-zh`, or `writing-ja`) for evidence and register.
- Load installed `write` (Waza) for AI-tell removal, minimal-diff edits, and punctuation. `write` wins on punctuation (no em-dash or en-dash); `writing-tech` wins on technical register and evidence.
- Strip chat-only markers (such as `write`'s `🥷` marker). Run `write` line-level per section in Stage 4 rather than restructuring the whole document.
- Deliver a standalone artifact without drafting history, keeping rejected options only when they justify a decision.

## Stages

### 1. Local context

- Offer the four stages and ask for the essentials in turn one (document type, audience, target decision, explicit scope/non-goals or threat model when relevant, language, output path or chat-only, and template) so the user can skip stages.
- Use local sources only (notes, repo code, docs, and git history). Ask the user to paste external excerpts instead of requesting SaaS connectors.
- Offer missing image alt text because text-only readers and non-multimodal tools cannot inspect raw images; draft alt text from descriptions, local files, or attached images.
- Ask numbered gap and trade-off questions until core facts settle.

### 2. Outline and section drafting

- Edit the document in place instead of reprinting whole drafts.
- Agree on an outline ordered around the decision (highest uncertainty first, summary last), then scaffold headings once without clobbering existing content.
- During Stage 2, apply structural changes only to the agreed outline and curated points.
- For each section, list local evidence first; when evidence is thin, ask focused questions, narrow the section, or mark `TBD` / `待补充` instead of padding.
- Curate numbered points unless the user supplied bullets or asked to draft directly, then draft tight prose preserving author phrasing.
- Ask what to cut after 2 to 3 light passes, then run one coherence read.

### 3. Blind-reader test

- Draft 3 to 6 realistic audience questions.
- With isolated subagents, spawn one given only the draft and questions (no history or repo access) to answer and flag ambiguities or contradictions. Without subagents, provide a copy-paste prompt and audit strictly from the draft text.
- Fix confirmed gaps or mark open decisions, then re-test changed sections only (maximum 2 rounds).

### 4. Polish and handoff

- Verify file paths, identifiers, links, alt text, and factual claims locally, flagging unverified items.
- Run in-place `writing-tech`, the matching language skill, and line-level `write` while leaving user-authored phrasing intact unless fixing typos or clear AI tells; clear `write`'s Punctuation Gate.
- Return the final path or text, verified checks, and open decisions even when `write` is active.

Ref: adapted from [anthropics/skills/doc-coauthoring](https://github.com/anthropics/skills/blob/00756142ab04c82a447693cf373c4e0c554d1005/skills/doc-coauthoring/SKILL.md).
