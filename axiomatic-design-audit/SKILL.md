---
name: axiomatic-design-audit
description: "Audits change propagation using MIT axiomatic design: maps functional requirements (FR) to design parameters (DP), builds the FR × DP matrix, and classifies designs as uncoupled, decoupled, or coupled via strongly connected components (SCCs). Use whenever assessing modularity, coupling, or change spread before refactoring a tangled codebase. Not for code style or line-level review."
when_to_use: "公理设计, 设计矩阵, 耦合度, 模块化程度, 重构前评估, 改动扩散, axiomatic design, design matrix, coupling audit, modularity, change propagation"
dispatch_intent: "Coupling and modularity audit via MIT axiomatic design matrix"
---

# Axiomatic design audit

Classify change propagation by mapping functional requirements (FRs) to design parameters (DPs) and reading the strongly connected component (SCC) condensation of the FR × DP matrix.

- **FR**: required outcome (never a mechanism).
- **DP**: concrete module or file set owning `FRi` (diagonal pair).
- **Matrix**: mark `(FRi, DPj)` when editing `DPj` forces rechecking `FRi` (directed edge `j → i`), or `?` when evidence is inconclusive.
- **Verdicts** (in SCC topological order, keeping each SCC contiguous):
  - **Uncoupled**: marks appear only on the diagonal, so modules can be replaced independently.
  - **Decoupled**: lower triangular with at least one off-diagonal mark, so changes propagate one way.
  - **Coupled**: at least one mark stays above the diagonal in every ordering (a multi-pair SCC cycle).

## Procedure

1. Fix one decomposition level because mixing levels invalidates the verdict.
2. Extract 5–15 FRs from docs, entry points, and module layout, assign one DP each, confirm both lists with the user before trusting the verdict, and flag shared or split DPs.
3. Fill confirmed edges from code evidence (imports, shared state, shared schemas, callbacks), keeping `?` separate.
4. Condense confirmed edges into SCCs, sort topologically with each SCC's pairs adjacent, and classify as `provisional` if `?` cells could change the verdict.
5. Report multi-pair SCCs listing all internal off-diagonal marks (including those below the diagonal), leaving inter-SCC edges in the matrix only. On request, propose the smallest decoupling fix per cycle (invert a dependency, split a dual-FR DP, or merge mutually dependent DPs), weighing complexity and performance cost and noting when a coupling is worth keeping.

**Worked example (3 FRs — `FR1` sign-in/`DP1` session, `FR2` export/`DP2` report, `FR3` ban/`DP3` admin)**:
- If `DP3` writes the session store, mark `(FR1, DP3)` and reorder `3, 1, 2` (**Decoupled**).
- If `DP1` also affects `FR3`, pairs `{1, 3}` form a cycle (**Coupled**).
- If `DP2` also affects `FR1`, the inter-SCC edge `(FR1, DP2)` stays non-cyclic when pair `2` is ordered first.

## Report template

Omit `Couplings` if uncoupled or decoupled, and omit `Unsettled cells` if no `?` cells exist:

```markdown
## Functional requirements
- FR1 — <outcome> → DP1 — <module>
## Design matrix
<rows = FR, cols = DP, in SCC topological order with each SCC grouped together: X confirmed, ? unsettled>
## Verdict
<Uncoupled | Decoupled | Coupled> [provisional] — <one-sentence reason>
## Couplings
### <pairs in one SCC>
- (FRi, DPj) — <mechanism of interference> — severity: <number of FRs changing DPj can disturb>
## Unsettled cells
- (FRi, DPj) — <evidence that would settle this cell>
```

## Interpret carefully

- **Integration FRs**: place them last and exclude their marks from coupling counts.
- **Safety fan-in**: judge deliberate multi-guard fan-in by whether each guard is configurable, replaceable, and independently testable.
- **Matrix as evidence, not a score**: type erasure, plugin registries, and dynamic dispatch can over-mark cells even when a stable contract contains propagation.

Ref: @goldengrape, <https://x.com/goldengrape/status/2125757143051809049>.
