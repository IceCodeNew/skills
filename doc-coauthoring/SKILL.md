---
name: doc-coauthoring
description: "Guides collaborative document authoring through local context gathering, section-by-section curation and drafting, blind reader testing, and in-place style polish. Use when drafting or co-authoring a substantial technical spec, RFC, PRD, design doc, ADR, architecture proposal, or decision doc with the user. Not for one-shot prose polishing (use write or writing-tech), project READMEs (use better-readme), or code reviews (use i-see-n)."
when_to_use: "doc-coauthoring, doc coauthoring, co-author a doc, draft a proposal, write a technical spec, tech spec, write an RFC, write a PRD, design doc, decision doc, ADR, architecture proposal, 协作写文档, 文档共创, 起草技术方案, 技术方案, 写设计文档, 架构文档, 写技术规格, 写决策文档, 需求文档, 写方案, 写 PRD, 写 RFC"
dispatch_intent: "Collaborative multi-stage authoring of technical specs, RFCs, PRDs, ADRs, proposals, and decision documents from local context"
---

# Doc co-authoring

Co-author a substantial document in four stages: gather local context, build sections iteratively, verify with a blind reader, and polish in place.

## Composition with writing skills

`doc-coauthoring` owns the collaborative workflow; installed writing skills own prose quality and punctuation.

- **Technical prose (`writing-tech` + language skill)**: If installed, load `writing-tech` with the document language's skill (`writing-en`, `writing-zh`, or `writing-ja`). They govern technical accuracy, evidence-backed claims, terminology, list-vs-prose layout, sparing bold, and neutral register throughout drafting and revision.
- **De-AI polish and punctuation (`write`, Waza's prose skill)**: If installed, load `write`. It governs AI-taste removal, minimal-diff editing, and punctuation (including no em-dash or en-dash in Chinese and English prose). When `write` and `writing-*` differ on punctuation, `write` wins; when they differ on register or evidence, `writing-tech` wins. Keep chat-only markers (such as `write`'s `🥷` reply prefix) out of the document text, whether saved to a file or returned in chat.
- **Structure vs polish**: During Stage 2, apply structural changes only to the agreed outline and curated points. During Stage 4, run `write` section by section in line-level mode (skip `mode-long-form` restructuring) so final polish never silently reorganizes agreed sections.
- **Final-state artifact**: Write the finished document to stand alone. Omit the drafting conversation, earlier draft revisions, and editorial turns. Keep rejected technical alternatives only when they justify a choice in the agreed outline.

## Entry and Stage 1: Local context gathering

When starting a substantial writing task, briefly offer the four-stage workflow and ask the Stage 1 questions in the same first turn so the user can either follow the stages, skip any stage, or draft directly.

1. Establish the essentials in one short round: document type, primary audience, intended decision or outcome, target language, destination file path (or chat-only), and any existing template.
2. Work strictly from local and user-supplied sources: user notes, local files, repository code, docs, configs, and git history. Inspect obvious local files immediately, or ask for entry-point paths when the repository is large or unfamiliar. Do not ask to connect external SaaS integrations; if external discussion or data is missing, ask the user to paste or export the relevant excerpts.
3. If editing an existing document whose images lack alt text, note that text-only readers and non-multimodal tools cannot inspect raw images and offer to add concise alt text from descriptions, local image files, or attached images.
4. Ask a concise numbered list of clarifying questions targeting real gaps, edge cases, and trade-offs so the user can answer in shorthand. Stop gathering once questions focus on trade-offs rather than basic facts.

## Stage 2: Section-by-section structure and drafting

Edit a local Markdown file (or draft in chat when no file is requested) with targeted in-place updates rather than reprinting the whole document on every turn.

1. **Agree on the outline**: Use the user's template or propose sections ordered around the core decision. Start with the section carrying the highest uncertainty (usually the proposal or technical approach) and draft summaries last.
2. **Scaffold once**: Create the file with agreed headings and brief placeholders. When revising an existing file, insert or mark only the agreed target sections in place without overwriting untouched content.
3. **Material gate before each section**: List the concrete facts, constraints, decisions, or local evidence available for that section. If material is thin, ask focused questions, narrow the section, or mark deferred items explicitly (for example, `TBD` / `待补充`) instead of padding with predictable talking points or invented examples.
4. **Curate before drafting**: If the user already gave complete bullets or asked to draft directly, skip brainstorming. Otherwise propose a concise numbered list of candidate points so the user can keep, drop, merge, or reorder them in shorthand before prose drafting.
5. **Draft and refine surgically**: Replace each placeholder with tight prose following active `writing-*` rules, then apply targeted edits from user feedback. Carry the author's wording choices into later sections. After two or three light iterations with no new substance, ask whether anything can be cut without losing meaning.
6. **Coherence pass**: Once all sections exist, read the whole document once to catch contradictions, repeated claims, or weak transitions before testing.

## Stage 3: Blind reader testing

Verify that a reader without drafting history can use the document without guessing missing context.

1. Draft 3-6 realistic questions the target audience would try to answer from the complete draft.
2. **If isolated subagents are available**: Spawn a fresh subagent given only the complete draft and those questions, with no conversation history and an explicit instruction not to read other repository files or external context. Ask it to answer each question from the draft alone and report ambiguities, unstated assumptions, or contradictions.
3. **If isolated subagents are unavailable**: Give the user the questions and a short copy-paste prompt to test in any fresh session, and perform a strict blind-reader audit against the current document alone.
4. Fix confirmed gaps or contradictions in the affected sections. For unresolved items the author has not decided, ask the user or mark them as explicit open decisions instead of guessing. Re-test only changed sections (at most two rounds) until no unflagged gaps remain.

## Stage 4: Final polish and handoff

1. Verify file paths, identifiers, links, image alt text, and technical facts against local sources; mark any unverified detail explicitly instead of stating it as fact.
2. Run an in-place pass with active `writing-tech` + language skill and `write` (section by section in line-level mode, leaving user-authored phrasing intact unless fixing typos or clear AI tells) to remove AI phrasing and redundant restatements while keeping agreed structure and technical precision.
3. If `write` is installed, run its Punctuation Gate on the final document (file or stdin) and fix every reported issue before returning.
4. Return the final document path (or text), a concise list of verified checks, and any remaining open decisions for the author's final read-through. Keep this handoff summary even when `write` is active.

Reference: adapted from [anthropics/skills/skills/doc-coauthoring](https://github.com/anthropics/skills/blob/00756142ab04c82a447693cf373c4e0c554d1005/skills/doc-coauthoring/SKILL.md) (`00756142ab04c82a447693cf373c4e0c554d1005`, unchanged at `main` `c82f95bc9d46711013adb11f692bcd915f559ce0`).
