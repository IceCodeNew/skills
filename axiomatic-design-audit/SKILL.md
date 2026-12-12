---
name: axiomatic-design-audit
description: "Audits how far a change spreads through a codebase with MIT axiomatic design. Maps functional requirements to design parameters, builds the design matrix, and classifies the design as uncoupled, decoupled, or coupled. Use when judging how coupled or modular a project is, or before planning a refactor of a tangled codebase. Not for code style or line-level code review."
when_to_use: "公理设计, 设计矩阵, 耦合度, 模块化程度, 好不好重构, 重构前评估, 改一处崩三处, 牵一发动全身, 改动扩散, axiomatic design, design matrix, design-matrix check, how coupled, coupling audit, modularity, refactorability, change propagation, before refactoring, tangled codebase"
dispatch_intent: "Coupling or modularity audit, change propagation, axiomatic design matrix, pre-refactor assessment of a tangled codebase"
---

# Axiomatic design audit

This audit classifies a codebase by how far a change spreads. It builds the design matrix of the codebase and reads the verdict from the shape of the matrix.

## Terms

- A **functional requirement (FR)** states what the system must do. It names an outcome, never a mechanism.
- A **design parameter (DP)** is the module or mechanism that satisfies one FR.
- The **design matrix** has one row per FR and one column per DP. FRi pairs with DPi on the diagonal.
- A cell holds a mark when a change to the DP of that column forces a recheck of the FR of that row.

## Verdicts

| Class | Matrix shape | Effect on changes |
| --- | --- | --- |
| Uncoupled | Diagonal | Each DP affects only its own FR. You can replace one module without a recheck of the rest. |
| Decoupled | Lower triangular with at least one off-diagonal mark after reordering | A change may require rechecking later FRs in that order. |
| Coupled | At least one mark above the diagonal in every order | A dependency cycle prevents a one-way sequence of checks. |

Keep each FR paired with its DP when reordering. For each off-diagonal mark at (FRi, DPj), draw an edge from pair j to pair i.

A **strongly connected component (SCC)** is a maximal set of pairs that can all reach one another. An edge belongs to a cycle exactly when both endpoints are in the same SCC. A one-way dependency between SCCs remains outside every cycle, regardless of its matrix position.

## Procedure

1. State the level of decomposition. Audit one level at a time, because a matrix that mixes levels supports no verdict.
2. Extract the FRs from the README, the docs, the entry points, and the module layout. Phrase each FR as an outcome. Aim for 5 to 15 FRs at the top level.
3. Assign one DP to each FR. Name the concrete module, subsystem, or file set that satisfies the FR.
4. Record a finding when two FRs claim the same DP, or when one FR needs two equal DPs.
5. Fill the matrix from code evidence, not from impressions. For each pair, ask whether a change to DPj forces a recheck of FRi. Treat imports, shared state, shared schemas, and callbacks as evidence. Mark a cell `?` when the evidence does not settle it.
6. Find the SCCs in the graph of confirmed dependencies. Keep `?` cells separate.
7. Collapse each SCC into one node and sort the resulting acyclic graph topologically. Keep each component's pairs together in the matrix.
8. Classify the design using the verdict table. If unresolved cells could change the verdict, mark it as provisional.
9. Report each SCC containing multiple pairs as a coupled group. List every off-diagonal mark within that group, including those below the diagonal. Keep dependencies between groups in the matrix only.
10. On request, propose one refactoring per coupling. Prefer the smallest change that breaks the corresponding dependency. Invert the dependency, split a DP that serves two FRs, or merge two DPs that depend on each other.

## Example

A three-FR audit of a small web service:

- FR1: users sign in and stay signed in → DP1: the session module
- FR2: users export a report file → DP2: the report generator
- FR3: admins ban a user → DP3: the admin panel

DP3 writes directly to the session store, so changing DP3 requires rechecking FR1. The only off-diagonal mark is at (FR1, DP3). Ordering the pairs as 3, 1, 2 moves that mark below the diagonal. The design is **decoupled**.

Now suppose changes to DP1 also require rechecking FR3. The new mark at (FR3, DP1) creates a cycle between pairs 1 and 3. Every order leaves one mark above the diagonal, so the design is **coupled**.

Suppose changes to DP2 also require rechecking FR1, adding (FR1, DP2). Pairs 1 and 3 form one SCC. Neither pair can reach pair 2. Place pair 2 first and report only the two dependencies between pairs 1 and 3 as cyclic.

## Report format

Use this template for the audit report:

```
## Functional requirements
FR1 — <outcome> → DP1 — <module>
...

## Design matrix
<the matrix in topological order of SCCs, with each SCC grouped together>

## Verdict
<Uncoupled | Decoupled | Coupled> <provisional if applicable> — <one sentence that gives the reason>

## Couplings
### <pairs in one SCC>
- FRi × DPj — <mechanism of interference> — severity: <number of FRs a change to DPj can disturb>

## Unsettled cells
- FRi × DPj — <the evidence that would settle this cell>
```

Omit the Couplings section for an uncoupled or decoupled verdict. Omit the Unsettled cells section when no cell holds a `?`.

## Read the result with care

- The FR list sets the value of the whole audit. A matrix built on missing or invented FRs looks precise and says nothing. Present the FR and DP lists for human confirmation before you trust the matrix. Fix the lists first when they are wrong.
- An integration FR is exempt from the diagonal test. An FR that assembles the parts into the working product depends on every DP by definition. Keep it as the last row, and do not count its marks as couplings.
- Intentional fan-in is not coupling. Several guards on one action, such as approval gates and policy checks before a send or a charge, can be a deliberate safety design. Check instead that each guard is configurable, replaceable, and testable on its own.
- Some designs resist the matrix. Type erasure, plugin registries, and runtime dispatch can fill a matrix with marks while a stable contract contains the real propagation. Report the matrix as evidence about change propagation, not as a score.
- Decoupling is a means, not the goal. The goal is a design that a maintainer can change without fear. Weigh the cost and the performance effect of each refactor move, and say when a coupling is worth its price.

Reference: @goldengrape, “MIT 公理设计” post and thread, https://x.com/goldengrape/status/2125757143051809049
