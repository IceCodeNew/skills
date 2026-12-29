# Tracking i-see-n review sources

Maintainer baseline: 2026-12-29. These revisions identify comparison points, not runtime dependencies or instructions to install a skill. Use the project's target versions when reviewing code.

## Check for changes

1. Find the check below. Each source key resolves to a GitHub repository, revision and path. The SHA identifies the entire upstream commit. Compare only the relevant paths, including renames. For example, in a local clone of `google/styleguide` after fetching `gh-pages`:

   ```sh
   git diff c0dac57f2c52b7ddd228d5ffdf4040436f4d8880 origin/gh-pages -- cppguide.md
   ```

2. Follow the repository's default branch unless a row specifies another branch. For Python, check the supported release branch as well when `/3/` changes releases. Review the affected passages before advancing a revision. A new commit elsewhere does not change a rule. If several checks share a revision, recheck all listed paths or split the row.
3. For a future source without a Git revision, save a dated, read-only web snapshot with the canonical URL, retrieval time in UTC, section and SHA-256 of the captured bytes. Compare the same section on refresh. Keep private inputs out of snapshots. All external sources below have Git revisions.

## Local decisions

`Local` means this project owns the decision. An upstream example can explain behavior without requiring our policy. The baseline is [IceCodeNew/skills at 7ecb85a](https://github.com/IceCodeNew/skills/tree/7ecb85a0624b700efdde7c9b31f49a34c22b5c4a/i-see-n), Git tree `f8b722e073b9be204ade377484983ed6c5078bb4`. Compare `git rev-parse HEAD:i-see-n` against the tree even after a squash merge. The earlier [module split](https://github.com/IceCodeNew/skills/commit/fd30f35ff141c85b860782cfe074f97ae1bb3665) records inherited rules.

| File under `i-see-n/` | Local scope at this baseline |
| --- | --- |
| `SKILL.md`, `profiles/fast.md` | Mode and file routing, project precedence, read-only and installation limits, incident threshold, no fast lookup, skill selection, advice and documentation consistency. See the skill table for providers. |
| `profiles/code.md` | Development only: trust assumptions, redesign threshold, bounded reads, feature parity, complete return values, configuration states, write integrity and heuristic controls. |
| `profiles/review.md` | Phase 1: revisions, stacks and integration, impact, boundaries, scope and orphan checks, migration and recovery, suppression policy, equivalent entry points, live configuration, async ownership, listener recovery, baseline comparison, bounds, sibling isolation, feature parity, reuse, heuristic inputs, stubs, config, filters, status, append and flush failures, simplification, metrics, deduplication, grading and reporting. |
| `profiles/deep.md` | Phase 2: specialist selection, lead responsibility, delegation, ablation permissions and controls, reconciliation and reporting. |
| `references/standards.md` | Applicability by target, safety priority, formatting exclusion, distinct risks, evidence, privacy and unavailable-source handling. Language details follow below. |

## Language checks

Fast entries live in `languages/<module>.md`. Deep entries live in `references/standards.md` except the Rust specialist route. The skill table covers language-specific loading. Source keys refer to the revision table below.

| Module | Fast and development | Deep |
| --- | --- | --- |
| `c-cpp` | Safe C skills: compiler modes, annotations, bounds, spans and unsafe escapes. Local: static review, mode fallback, append target type and header compatibility. | CERT: C and C++ integer conversions, overflow, bounds, lifetime, deallocation, exceptions, invalidation and ordering. Google C++: direct includes, conversions and intended overrides. Local: shared-header build matrix, layout, linkage, ownership across boundaries and unit semantics. |
| `go` | Local: failed writes cannot report success. JetBrains: version selection. Local: run per affected module and report skips. Go: vet, test and race flags. Local: pre-submit timing and package scope. | Google Go: error and concurrency conventions. Go: error identity, context cancellation and short I/O. Local: trace goroutine exit and assign responsibility for channel closure. |
| `python` | Local: static metadata review, no shims, minimum syntax and service interpreter. CPython: `mkstemp`, `replace`, `link`, `unlink`. Local: sibling staging and overwrite vs no-clobber sequence. | CPython: security warnings, imports, process starts, cleanup, temporary files and the programming FAQ on mutable defaults and loop captures. Google Python: mutable defaults. Local: distinguish intentional sharing from cross-call leakage. |
| `rust` | Local: stale writes, partial restore, cancellation, restart and item isolation. | Rust Reference: aliasing, initialization, FFI, lifetimes, drop order and narrowing casts. Rust core: `Result` iteration and `flatten`/`filter_map`. Local: require error accounting only when the contract needs it. Local: suspension, lock scope, blocking, panics, feature and persistence parity. Trail of Bits: Rust specialist. |
| `shell` | Google Shell: pipeline status in Bash. Local: dialect support and combined script paths. | Google Shell: quoting, splitting, globs, pipelines, subshells and masked declaration status. Local: build expansion, dialect differences, empty and option-like arguments, final lines, trap cleanup and applying the status check to `export`. |
| `typescript` | ECMAScript: JSON omissions vs null. Local: wire semantics, retries, visible read errors, selection, undo and late responses. | ECMAScript: number, array, JSON, receiver and promise semantics. Google JS: array length vs data. Google TS: detached methods, assertions and non-null assumptions. Node: child arguments and environment. Local: runtime validation, completion order and listener cleanup. |

## Language source revisions

| Key | Repository and commit SHA | Paths and sections |
| --- | --- | --- |
| CERT | [cmu-sei/secure-coding-standards](https://github.com/cmu-sei/secure-coding-standards/tree/053d20aeb88287143db7d26d8e96b5dc675e4de7) `053d20aeb88287143db7d26d8e96b5dc675e4de7` | `content/4.sei-cert-c-coding-standard/03.rules` and `content/5.sei-cert-cpp-coding-standard/3.rules`: INT, ARR, MEM, EXP, ERR and CTR as applicable. |
| Google C++, Go, Python, Shell, JS, TS | [google/styleguide](https://github.com/google/styleguide/tree/c0dac57f2c52b7ddd228d5ffdf4040436f4d8880) `c0dac57f2c52b7ddd228d5ffdf4040436f4d8880` | `gh-pages`: `cppguide.md`, `go/{guide,decisions,best-practices}.md`, `pyguide.md`, `shellguide.md`, `jsguide.md`, `tsguide.md`. |
| CPython | [python/cpython](https://github.com/python/cpython/tree/7697aa0ba79735924861dd7ce00205f6c22b4535) `7697aa0ba79735924861dd7ce00205f6c22b4535` | `3.15`: `Doc/library/{security_warnings,os,tempfile,multiprocessing}.rst`, `Doc/faq/programming.rst`. The moving `/3/` page is not a version pin. |
| Go | [golang/go](https://github.com/golang/go/tree/d8a24c1c9c551029d7e96bede05c9824b3d5a9aa) `d8a24c1c9c551029d7e96bede05c9824b3d5a9aa` | `src/cmd/go/internal/{test,vet,work}`, `src/{context,errors,io}`. |
| Rust Reference | [rust-lang/reference](https://github.com/rust-lang/reference/tree/e88e83147c199adbf35ebf3619278fb20d310037) `e88e83147c199adbf35ebf3619278fb20d310037` | `src/{behavior-considered-undefined,destructors,expressions/operator-expr}.md`. |
| Rust core | [rust-lang/rust](https://github.com/rust-lang/rust/tree/e90710c986f0362715e1d2c65008dccd01374166) `e90710c986f0362715e1d2c65008dccd01374166` | `library/core/src/{result,iter/traits/iterator}.rs`. |
| ECMAScript | [tc39/ecma262](https://github.com/tc39/ecma262/tree/db75a09a00ea648ad4e66657162e7b43f21922f8) `db75a09a00ea648ad4e66657162e7b43f21922f8` | `spec.html`: Number, Array constructor, JSON.stringify, OrdinaryCallBindThis and Promise objects. |
| Node | [nodejs/node](https://github.com/nodejs/node/tree/d96d70a642de0c9bdd6f8fa505ef17e4e7321c19) `d96d70a642de0c9bdd6f8fa505ef17e4e7321c19` | `doc/api/child_process.md`: spawn arguments and `env`. |

## Skill revisions

These are provider baselines, not a claim that every upstream instruction was adopted. Unless specified, compare `skills/<name>/SKILL.md` and its referenced files. For the local [testing-discipline](https://github.com/IceCodeNew/skills/blob/fd30f35ff141c85b860782cfe074f97ae1bb3665/testing-discipline/SKILL.md) skill, compare `git diff fd30f35ff141c85b860782cfe074f97ae1bb3665 HEAD -- testing-discipline/`. This mainline revision tracks the skill independently of the `i-see-n` tree.

| Phase and skills | Repository and commit SHA |
| --- | --- |
| Fast: writing-tech, writing-en, writing-zh, writing-ja | [IceCodeNew/the-elements-of-style](https://github.com/IceCodeNew/the-elements-of-style/tree/bdc1395b56e2a79873d9085f561b8d7da2bb9d62) `bdc1395b56e2a79873d9085f561b8d7da2bb9d62` |
| Fast: ux-writing | [scarletkc/agents](https://github.com/scarletkc/agents/tree/0fbdae0a8189e343c43d030f824601dea3d20381) `0fbdae0a8189e343c43d030f824601dea3d20381` |
| Fast: better-readme | [tommy0103/better-readme-skill](https://github.com/tommy0103/better-readme-skill/tree/fa3dce198b4b6f798ffc61c6483e7e7aa15b8cde) `fa3dce198b4b6f798ffc61c6483e7e7aa15b8cde` |
| Fast: reclaim-code-entropy | [Yevanchen/reclaim-code-entropy](https://github.com/Yevanchen/reclaim-code-entropy/tree/9e6482e45814076b9710b55c8dcbb064ba4b7977) `9e6482e45814076b9710b55c8dcbb064ba4b7977` |
| C/C++ development: safe-c, safe-cxx | [safe-c-project/safe-c-skill](https://github.com/safe-c-project/safe-c-skill/tree/20d897be07351625767655898fc647ee5bd57c9b) `20d897be07351625767655898fc647ee5bd57c9b` |
| Fast: modular-go, friendly-python, fast-rust | [IceCodeNew/psiace-skills](https://github.com/IceCodeNew/psiace-skills/tree/fc3c6aa858b32336c5afc35d055b1d6bffdd8bcf) `fc3c6aa858b32336c5afc35d055b1d6bffdd8bcf` |
| JetBrains: `plugin/skills/use-modern-go/SKILL.md` | [JetBrains/go-modern-guidelines](https://github.com/JetBrains/go-modern-guidelines/tree/155dc7ca10da5e1f6c841503086957b1b37f5815) `155dc7ca10da5e1f6c841503086957b1b37f5815` |
| Fast: pydantic | [pydantic/skills](https://github.com/pydantic/skills/tree/4de843281f5c2799548c39162b248141db03d39d) `4de843281f5c2799548c39162b248141db03d39d` |
| Trail of Bits: `plugins/<name>/skills/<name>/SKILL.md`. Development: modern-python. Deep: sharp-edges, differential-review, supply-chain-risk-auditor, agentic-actions-auditor, rust-review. | [trailofbits/skills](https://github.com/trailofbits/skills/tree/c8b882174a4a67ef0ff56ea9eb1f02fd62e764e5) `c8b882174a4a67ef0ff56ea9eb1f02fd62e764e5` |
