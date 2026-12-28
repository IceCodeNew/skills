# Code self-checks (development only)

Load in development for code, tests, scripts, schemas, CI, build, or design changes. Skip on docs-only edits and in review.

- **Boundaries and non-goals**: for guardrails, validators, parsers, or policy checks, document the trust boundary, guaranteed invariants, and non-goals beside the entry point and in user docs.
  - Stop incremental patching when repeated fixes fail to converge or drift past the boundary, and reassess the design.
- **Bounds and hot paths**: bound untrusted or large stream reads and searches explicitly, and verify default or feature-off parity when modifying shared hot paths.
- **Contracts and persistence**: return complete values matching the declared contract, handle unset/empty/invalid/sentinel config values explicitly without silent coercion, and guard persisted writes against partial failure or corruption.
- **Heuristics**: test fuzzy matching or heuristic rules against valid inputs and reversed input order so they do not misfire or produce unstable ordering.
