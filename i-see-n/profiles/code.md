# Code self-checks (development only)

Load in development for code, tests, scripts, schemas, CI, build, or design changes. Skip on docs-only edits and in review (review uses the full checklist in [`review.md`](review.md)).

- **Comments and splits**: preserve existing load-bearing and doc-generated comments accurately beside the code they govern, and keep helper splits intact across refactors or squashes.
- **Bounds and hot paths**: push filters upstream to the data source, bound stream reads and fallback searches (with an incumbent upper bound), and verify feature-off parity when changing shared hot paths.
- **Contracts and I/O**: return complete values (no placeholder stubs, and no borrowed views that can dangle or alias mutated backing storage). Unless the config contract distinguishes unset (inherit) from explicit off, treat unset, empty (`VAR=`), and explicit-off boolean toggles identically as silent off, warning only on invalid non-empty values; document numeric sentinels (such as `0` = unlimited) explicitly. Before appending to a file, verify regular-file type (rejecting FIFOs or pipes) and expected header or schema; when rewriting persisted state files, use atomic temp-file replacement.
- **Heuristics**: test fuzzy or reorder rules against reversed-order inputs and already-valid tokens, and give language- or format-specific heuristics a scoped home instead of mixing them into generic code.
