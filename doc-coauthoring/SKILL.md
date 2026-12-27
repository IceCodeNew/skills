---
name: doc-coauthoring
description: "Guides four-stage collaborative authoring of technical specs, RFCs, PRDs, design docs, ADRs, and architecture proposals from local context through section drafting, blind-reader testing, and in-place polish. Use whenever drafting or co-authoring a substantial technical or decision document with the user. Not for one-shot prose polish (use write or writing-tech), READMEs (use better-readme), or code reviews (use i-see-n)."
when_to_use: "doc-coauthoring, co-author a doc, technical spec, RFC, PRD, design doc, decision doc, ADR, architecture proposal, 协作写文档, 起草技术方案, 设计文档, 架构文档, 决策文档, 需求文档"
dispatch_intent: "Four-stage collaborative authoring of technical specs, RFCs, PRDs, ADRs, and decision docs"
---

# Doc co-authoring

Co-author substantial documents in four stages so structure settles before prose and blind readers expose hidden assumptions.

- **Writing skill composition**: load installed `writing-tech` + language skill (`writing-en`/`zh`/`ja`) for evidence/register and installed `write` (Waza) for AI-tell removal, minimal-diff edits, and punctuation (`write` wins on punctuation, no em/en-dash; `writing-tech` wins on register/evidence). Strip chat-only markers (e.g. `🥷`). Run `write` line-level per section in Stage 4 (no whole-doc restructuring). Deliver a standalone artifact without drafting history (keep rejected options only when justifying decisions).

## Stages

1. **Local context**: offer the four stages and ask essentials in turn one (doc type, audience, target decision, language, path or chat-only, template) so the user can skip stages. Use local sources only (notes, repo code/docs/git); ask the user to paste external excerpts instead of requesting SaaS connectors. Offer missing image alt text (text-only readers and non-multimodal tools cannot inspect raw images; draft from descriptions, local files, or attached images); ask numbered gap/trade-off questions until facts settle.
2. **Outline & section drafting**: edit in place instead of reprinting whole drafts. Agree on an outline ordered around the decision (highest uncertainty first, summary last); scaffold headings once without clobbering existing content. During Stage 2, apply structural changes only to the agreed outline and curated points. Per section, list local evidence (ask focused questions, narrow the section, or mark `TBD`/`待补充` rather than padding), curate numbered points unless bullets were supplied or asked to draft directly, draft tight prose preserving author phrasing, ask what to cut after 2–3 light passes, then run one coherence read.
3. **Blind-reader test**: draft 3–6 audience questions. With isolated subagents, spawn one given only the draft and questions (no history/repo access) to answer and flag ambiguities/contradictions; without subagents, give a copy-paste prompt and audit strictly from the draft. Fix confirmed gaps or mark open decisions; re-test changed sections only (max 2 rounds).
4. **Polish & handoff**: verify paths, identifiers, links, alt text, and facts locally (flag unverified items); run in-place `writing-tech` + language skill + line-level `write` (leaving user-authored phrasing intact unless fixing typos or clear AI tells) and clear `write`'s Punctuation Gate; return final path/text, verified checks, and open decisions even when `write` is active.

Ref: adapted from [anthropics/skills/doc-coauthoring](https://github.com/anthropics/skills/blob/00756142ab04c82a447693cf373c4e0c554d1005/skills/doc-coauthoring/SKILL.md).
