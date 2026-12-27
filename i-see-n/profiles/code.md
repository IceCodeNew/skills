# Code self-checks

Load for code, tests, scripts, schemas, CI/build, or design changes (skip for docs-only edits) to prevent recurring regressions:

- **Bounds & pushdown**: push filters to the data source (pathspec, subtree, or predicate) so upstream does not stream irrelevant data; cap stream bytes/items at chunk boundaries; skip unlocatable noise per item instead of dropping the containing unit; pass an incumbent upper bound into fallback searches to prevent quadratic blowups.
- **Reuse & hot paths**: reuse existing repo primitives before adding helpers; benchmark feature-off baselines when changing shared infrastructure so disabled features add zero latency or memory regression.
- **Heuristics & contracts**: test fuzzy or reorder rules against reversed-order inputs, already-valid tokens, and short low-signal inputs (especially before refusing writes or auto-correcting); return complete values without placeholders or borrowed views; treat unset, empty (`VAR=`), and explicit-off boolean toggles identically as silent off, warning only on invalid non-empty values.
- **Config, I/O & symmetry**: prefer authoritative CLI or library entry points over partial config parsers; before appending, check regular-file type (avoiding blocking FIFOs/pipes) and schema/header match, then check flush/close errors; apply exclusion filters and overrides symmetrically across all affected paths and match status messages to the branch actually taken.
