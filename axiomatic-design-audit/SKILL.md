---
name: axiomatic-design-audit
description: "Audits how far a change spreads through a codebase with MIT axiomatic design. Maps functional requirements to design parameters, builds the design matrix, and classifies the design as uncoupled, decoupled, or coupled. Use when judging how coupled or modular a project is, or before planning a refactor of a tangled codebase. Not for code style or line-level code review."
when_to_use: "公理设计, 设计矩阵, 耦合度, 模块化程度, 好不好重构, 重构前评估, 改一处崩三处, 牵一发动全身, 改动扩散, axiomatic design, design matrix, design-matrix check, how coupled, coupling audit, modularity, refactorability, change propagation, before refactoring, tangled codebase"
dispatch_intent: "Coupling or modularity audit, change propagation, axiomatic design matrix, pre-refactor assessment of a tangled codebase"
---

# Axiomatic design audit

Classify how far a change spreads through a codebase by building an FR × DP design matrix and reading the verdict from its shape.

## Core concepts and verdicts

- **Functional requirement (FR)**: what the system must achieve — always an outcome, never a mechanism.
- **Design parameter (DP)**: the concrete module, subsystem, or file set that satisfies one FR (`FRi` pairs with `DPi` on the diagonal).
- **Design matrix**: rows are FRs, columns are DPs. Mark cell `(FRi, DPj)` when changing `DPj` forces a recheck of `FRi` (directed edge `j → i`), or `?` when evidence is inconclusive.
- **Strongly connected component (SCC)**: a maximal set of `(FR, DP)` pairs that can all reach one another. An edge is cyclic if and only if both endpoints belong to the same SCC; one-way dependencies between SCCs are never cyclic regardless of matrix position.

| Class | Matrix shape (after reordering paired FR/DP) | Effect on changes |
| --- | --- | --- |
| Uncoupled | Diagonal | Each DP affects only its own FR; modules can be replaced independently. |
| Decoupled | Lower triangular (≥1 off-diagonal mark) | Changes propagate one way in topological order. |
| Coupled | ≥1 mark above the diagonal in every order | A dependency cycle prevents a one-way sequence of checks. |

## Procedure

1. Fix one level of decomposition and audit it alone, because a matrix that mixes levels supports no verdict.
2. Extract 5–15 top-level FRs (phrased as outcomes) from the README, docs, entry points, and module layout, then assign one DP to each. Flag when two FRs share one DP or one FR splits across two equal DPs.
3. Fill the matrix from code evidence — imports, shared state, shared schemas, callbacks — not impressions. Keep `?` cells separate from confirmed edges.
4. Compute SCCs over confirmed edges, condense each SCC into one node, and sort topologically with each SCC's pairs adjacent. Classify per the verdict table, marking `provisional` if `?` cells could change the verdict.
5. Report every multi-pair SCC as a coupled group, listing all internal off-diagonal marks (including those below the diagonal). Leave inter-SCC dependencies in the matrix only.
6. On request, propose the smallest refactoring per cycle: invert a dependency, split a DP serving two FRs, or merge two mutually dependent DPs.

## Example

Three-FR audit of a small web service:

- `FR1`: users sign in and stay signed in → `DP1`: session module
- `FR2`: users export a report file → `DP2`: report generator
- `FR3`: admins ban a user → `DP3`: admin panel

1. **Decoupled**: `DP3` writes directly to the session store, marking `(FR1, DP3)`. Reordering pairs as `3, 1, 2` places the mark below the diagonal.
2. **Coupled**: if changing `DP1` also forces rechecking `FR3`, `(FR3, DP1)` creates a `{1, 3}` cycle — every order leaves a mark above the diagonal.
3. **Inter-SCC edge stays non-cyclic**: if `DP2` also affects `FR1`, adding `(FR1, DP2)`, pairs `{1, 3}` form one SCC that cannot reach pair `2`. Order pair `2` first and report only the two marks between `{1, 3}` as cyclic.

## Report format

Use this template, omitting `Couplings` unless coupled and omitting `Unsettled cells` when no `?` cells exist:

```markdown
## Functional requirements
FR1 — <outcome> → DP1 — <module>

## Design matrix
<rows = FR, cols = DP, in SCC topological order with each SCC grouped together>

## Verdict
<Uncoupled | Decoupled | Coupled> [provisional] — <one-sentence reason>

## Couplings
### <pairs in one SCC>
- FRi × DPj — <mechanism of interference> — severity: <number of FRs changing DPj can disturb>

## Unsettled cells
- FRi × DPj — <evidence that would settle this cell>
```

## Read the result with care

- **Confirm FRs and DPs first**: a matrix built on missing or invented FRs looks precise while saying nothing. Present the lists for human confirmation before trusting the verdict.
- **Exempt integration FRs**: an FR that assembles parts into the working product depends on every DP by definition. Place it in the last row and exclude its marks from coupling counts.
- **Distinguish intentional safety fan-in**: multiple guards on one action (approval gates, policy checks) can be deliberate safety design rather than coupling; check instead that each guard is configurable, replaceable, and independently testable.
- **Treat the matrix as evidence, not a score**: type erasure, plugin registries, and runtime dispatch can over-mark a matrix even when a stable contract contains real propagation.
- **Weigh refactor cost**: decoupling is a means toward safe maintenance, not the end goal. Account for complexity and performance cost, and note when a coupling is worth keeping.

Reference: @goldengrape, “MIT 公理设计” post and thread, <https://x.com/goldengrape/status/2125757143051809049>
