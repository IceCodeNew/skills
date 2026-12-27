# Code self-checks

Load for code, tests, scripts, schemas, CI, build, or design changes (skip for docs-only edits). Keep development guidance focused on non-obvious failure modes; full verification checklists live in [`review.md`](review.md).

- **Readability and comments**: keep names, structure, and helper splits clear across every change, and preserve existing load-bearing or doc-generated comments accurately beside the code they govern.
- **Bounds and hot paths**: push filters upstream to the data source, bound stream reads and fallback searches (with an incumbent upper bound), and verify feature-off parity when changing shared hot paths.
- **Contracts and I/O**: return complete self-contained values (no placeholders or borrowed views); treat unset, empty (`VAR=`), and explicit-off boolean toggles identically as silent off; check file type (rejecting FIFOs/pipes) and schema before appending.
- **Heuristics**: test fuzzy or reorder rules against reversed-order inputs and already-valid tokens, and give language- or format-specific heuristics a scoped home instead of mixing them into generic code.
