---
name: axiomatic-design-audit
description: "Audits change propagation using MIT axiomatic design: maps functional requirements (FR) to design parameters (DP), builds the FR × DP matrix, and classifies designs as uncoupled, decoupled, or coupled via SCCs. Use whenever assessing modularity, coupling, or change spread before refactoring a tangled codebase. Not for code style or line-level review."
when_to_use: "公理设计, 设计矩阵, 耦合度, 模块化程度, 重构前评估, 改动扩散, axiomatic design, design matrix, coupling audit, modularity, change propagation"
dispatch_intent: "Coupling and modularity audit via MIT axiomatic design matrix"
---

# Axiomatic design audit

Classify change propagation by building an FR × DP matrix and reading its SCC condensation.

- **FR**: required outcome (not mechanism). **DP**: module/file set owning `FRi` (diagonal pair).
- **Matrix**: mark `(FRi, DPj)` if editing `DPj` forces rechecking `FRi` (`j → i`), or `?` if inconclusive.
- **SCC**: maximal mutually reachable `(FR, DP)` set; only intra-SCC edges are cyclic.
- **Verdicts** (after topological SCC order): **Uncoupled** = diagonal (independent swaps); **Decoupled** = lower triangular with ≥1 off-diagonal mark (one-way propagation); **Coupled** = ≥1 mark above diagonal in every order (cycle).

## Procedure

1. Fix one decomposition level (mixing levels invalidates the verdict).
2. Extract 5–15 FRs from docs/entry points/layout, pair one DP each, confirm lists with the user, and flag shared/split DPs.
3. Fill confirmed edges from code (imports, shared state/schemas, callbacks); keep `?` separate.
4. Condense confirmed edges into SCCs, topologically sort with each SCC contiguous, and classify (`provisional` if `?` could alter the verdict).
5. Report multi-pair SCCs with all internal off-diagonal marks (inter-SCC edges stay in the matrix only). On request, propose the smallest fix per cycle (invert dependency, split dual-FR DP, or merge mutually dependent DPs), weighing complexity and perf cost.

## Report format and caveats

Sections (omit `Couplings` if uncoupled/decoupled, `Unsettled cells` if no `?`): `## Functional requirements` (`FR1 — <outcome> → DP1 — <module>`), `## Design matrix`, `## Verdict` (`<Class> [provisional] — <reason>`), `## Couplings` (`### <SCC>` / `- FRi × DPj — <mechanism> — severity: <count>`), `## Unsettled cells` (`- FRi × DPj — <evidence needed>`).

Place integration FRs last and exclude them from coupling counts; verify deliberate safety fan-in via configurability and independent testability; treat dynamic dispatch/registries as evidence, not a score. Ref: @goldengrape, <https://x.com/goldengrape/status/2125757143051809049>.
