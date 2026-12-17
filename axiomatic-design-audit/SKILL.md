---
name: axiomatic-design-audit
description: "Audits change propagation with MIT axiomatic design: maps functional requirements to design parameters, builds the design matrix, and classifies the design as uncoupled, decoupled, or coupled. Use when judging modularity or before refactoring a tangled codebase. Not for code style or line-level review."
when_to_use: "公理设计, 设计矩阵, 耦合度, 模块化程度, 好不好重构, 重构前评估, 改一处崩三处, 牵一发动全身, 改动扩散, axiomatic design, design matrix, design-matrix check, how coupled, coupling audit, modularity, refactorability, change propagation, before refactoring, tangled codebase"
dispatch_intent: "Coupling or modularity audit, change propagation, axiomatic design matrix, pre-refactor assessment of a tangled codebase"
---

# Axiomatic design audit

Classify change propagation with an FR × DP design matrix: **FR** = functional requirement (outcome, not mechanism); **DP** = module/file set satisfying one FR; mark `(FRi, DPj)` if changing DPj forces rechecking FRi (edge `j → i`), or `?` if inconclusive. **SCC** = maximal mutually reachable `(FR, DP)` set; an edge is cyclic iff both endpoints share an SCC.

| Class | Condensed topological shape | Effect |
|---|---|---|
| Uncoupled | Diagonal | Each DP affects only its FR. |
| Decoupled | Lower triangular (≥1 off-diagonal) | One-way propagation in topological order. |
| Coupled | ≥1 mark above diagonal in all orders | Cycle blocks one-way checks. |

## Procedure

1. Fix one decomposition level; extract 5–15 top-level FRs from docs/entry points/layout and assign one DP each (flag shared DPs or split FRs).
2. Fill marks from code evidence only (imports, shared state/schemas, callbacks); keep `?` separate.
3. Compute SCCs on confirmed edges, condense, and topologically sort with each SCC's pairs adjacent; classify per table (`provisional` if `?` could change verdict).
4. Report multi-pair SCCs as coupled groups listing all internal off-diagonal marks (inter-SCC edges stay in matrix only). On request, propose the smallest decoupling move per cycle (invert dependency, split DP, or merge mutual DPs).

## Report format

```
## Functional requirements
FR1 — <outcome> → DP1 — <module>
## Design matrix
<rows = FR, cols = DP, in SCC topological order>
## Verdict
<Uncoupled | Decoupled | Coupled> [provisional] — <one-sentence reason>
## Couplings  (omit unless coupled)
### <SCC pairs>
- FRi × DPj — <mechanism> — severity: <FRs disturbed by DPj>
## Unsettled cells  (omit if no ?)
- FRi × DPj — <evidence needed>
```

## Caveats

Confirm FR/DP lists with a human first. Place integration FRs last (exempt from coupling counts). Deliberate safety fan-in (guards/gates) is not coupling; verify each is configurable and independently testable. Dynamic dispatch/registries can over-mark despite stable contracts—treat the matrix as evidence, not a score. Weigh refactor cost/performance and note when a coupling is worth keeping.

Reference: @goldengrape, “MIT 公理设计”, <https://x.com/goldengrape/status/2125757143051809049>
