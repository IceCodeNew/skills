# Code self-checks (development only)

Load in development for code, tests, scripts, schemas, CI, build, or design changes. Skip on docs-only edits and in review (review uses the full checklist in [`review.md`](review.md)).

- **Boundaries and non-goals**: for guardrails, validators, parsers, or policy checks, document the trust boundary, guaranteed invariants, and explicit non-goals beside the entry point and in user docs. Stop incremental patching when repeated fixes fail to converge or drift past the stated boundary, and step back to reassess the design or boundary.
- **Bounds and hot paths**: bound untrusted or large stream reads and searches explicitly, and verify default or feature-off parity when modifying shared hot paths.
- **Contracts and persistence**: return complete values matching the declared contract, handle configuration edge values (unset, empty, invalid, and sentinel values) explicitly without silent coercion, and ensure persisted writes handle partial failures or corruption safely.
- **Heuristics**: when adding fuzzy matching or heuristic rules, verify they do not misfire on valid inputs or produce unstable ordering, and keep domain- or format-specific heuristics isolated from generic layers.
