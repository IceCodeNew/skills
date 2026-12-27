---
name: doc-coauthoring
description: "Guides four-stage collaborative authoring of technical specs, RFCs, PRDs, design docs, ADRs, and architecture proposals from local context through section drafting, blind-reader testing, and in-place polish. Use whenever drafting or co-authoring a substantial technical or decision document with the user. Not for one-shot prose polish (use write or writing-tech), READMEs (use better-readme), or code reviews (use i-see-n)."
when_to_use: "doc-coauthoring, co-author a doc, technical spec, RFC, PRD, design doc, decision doc, ADR, architecture proposal, 协作写文档, 起草技术方案, 设计文档, 架构文档, 决策文档, 需求文档"
dispatch_intent: "Four-stage collaborative authoring of technical specs, RFCs, PRDs, ADRs, and decision docs"
---

# Doc co-authoring

Co-author substantial documents in four stages so structure settles before prose and blind readers expose unstated assumptions.

- **Writing skill composition**: load installed `writing-tech` + language skill (`writing-en`/`zh`/`ja`) for evidence, terminology, and neutral register, plus installed `write` (Waza) for AI-tell removal, minimal-diff edits, and punctuation (no em/en-dash). `write` wins on punctuation; `writing-tech` wins on register/evidence. Strip chat-only markers (e.g. `🥷`) from doc text. Run `write` line-level per section in Stage 4 (no whole-doc restructuring). Deliver a standalone final artifact without drafting history (keep rejected options only when justifying decisions).

## Stages

1. **Local context**: offer the four stages and ask essentials in turn one (doc type, audience, target decision, language, file path or chat-only, template) so the user can skip stages or draft directly. Use local sources only (notes, repo code/docs/git); ask the user to paste missing external excerpts instead of requesting SaaS connectors. Offer alt text for images lacking it. Ask a short numbered list of gap/trade-off questions and stop once basic facts settle.
2. **Outline & section drafting**: edit in place rather than reprinting whole drafts. Agree on an outline ordered around the core decision (highest uncertainty first, summary last); scaffold headings once without clobbering existing content. Before each section, list concrete local evidence (mark `TBD`/`待补充` rather than padding thin material), curate numbered points unless bullets were supplied, draft tight prose, carry author phrasing forward, ask what to cut after 2–3 light passes, then run one full coherence read.
3. **Blind-reader test**: draft 3–6 audience questions. With isolated subagents, spawn one given only the draft and questions (no history/repo access) to answer and flag ambiguities/contradictions; without subagents, give the user a copy-paste prompt and audit strictly from the draft. Fix confirmed gaps or mark open decisions; re-test changed sections only (max 2 rounds).
4. **Polish & handoff**: verify paths, identifiers, links, alt text, and facts against local sources (flag unverified items); run in-place `writing-tech` + language skill + line-level `write` and clear `write`'s Punctuation Gate; return final path/text, verified checks, and open decisions even when `write` is active.

Ref: adapted from [anthropics/skills/doc-coauthoring](https://github.com/anthropics/skills/blob/00756142ab04c82a447693cf373c4e0c554d1005/skills/doc-coauthoring/SKILL.md).
