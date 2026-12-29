# Sources for the review checks in [#36](https://github.com/IceCodeNew/skills/pull/36)

Comparison baseline: 2026-12-29. Only new or materially changed checks are listed. The revisions below are for maintainers, not runtime version requirements.

## Fast

- Local incident checks: compare equivalent entry points and runtimes, check live configuration after reload, verify the object and attempt before asynchronous writes, restore listeners on retry and compare failures against the base in the same environment. The language modules apply these lessons to append targets, failed writes, service interpreters, restart consistency, script combinations and stale UI state.
- Python: CPython documents the effects of `mkstemp`, `replace`, `link` and `unlink`. The distinction between cleaning up a linked temporary name and a consumed one is a local application of those contracts.
- Go development: Go documents the vet subset run by tests and the race flag. Running vet separately before submission and limiting race tests to concurrency changes are local choices.

## Deep

| Check | Source and scope |
| --- | --- |
| C and C++ | CERT by compilation mode: integer and memory rules, array bounds, error handling, container invalidation and ordering. Google C++: direct includes, accidental conversions and intended overrides. Comparing shared headers across supported modes is local policy. |
| Go | Google Go: errors and concurrency. Go: error identity, cancellation, short I/O and closed-channel behavior. Trace goroutine exit and who closes each channel to apply those contracts. |
| Python | CPython: security warnings, imports, process startup, cleanup and temporary files. Programming FAQ: shared defaults and late binding in loops. Google Python also covers mutable defaults. |
| Rust | Rust Reference: aliasing, initialization, lifetime, drop order and narrowing casts. Rust core: iteration over `Result`, `flatten` and `filter_map`. The caller determines whether losing errors is acceptable. Cancellation at each suspension and panic paths are local checks. |
| Shell | Google Shell: quoting, splitting, globbing, subshells and declaration status in Bash. Local extensions: empty and option-like arguments, unterminated lines, trap cleanup and masked status with `export`. |
| JS and TS | Google JS: array length vs data. Google TS: detached methods and assertions hiding missing fields or nulls. ECMAScript: receiver, array, number and promise semantics. Runtime validation, completion order and listener cleanup depend on the application. |

## Language source revisions

| Key | Repository and commit SHA | Paths and sections |
| --- | --- | --- |
| CERT | [cmu-sei/secure-coding-standards](https://github.com/cmu-sei/secure-coding-standards/tree/053d20aeb88287143db7d26d8e96b5dc675e4de7) `053d20aeb88287143db7d26d8e96b5dc675e4de7` | `content/4.sei-cert-c-coding-standard/03.rules` and `content/5.sei-cert-cpp-coding-standard/3.rules`: INT, ARR, MEM, EXP, ERR and CTR as applicable. |
| Google C++, Go, Python, Shell, JS, TS | [google/styleguide](https://github.com/google/styleguide/tree/c0dac57f2c52b7ddd228d5ffdf4040436f4d8880) `c0dac57f2c52b7ddd228d5ffdf4040436f4d8880` | `gh-pages`: `cppguide.md`, `go/{guide,decisions,best-practices}.md`, `pyguide.md`, `shellguide.md`, `jsguide.md`, `tsguide.md`. |
| CPython | [python/cpython](https://github.com/python/cpython/tree/7697aa0ba79735924861dd7ce00205f6c22b4535) `7697aa0ba79735924861dd7ce00205f6c22b4535` | `3.15`: `Doc/library/{security_warnings,os,tempfile,multiprocessing}.rst`, `Doc/faq/programming.rst`. The moving `/3/` page is not a version pin. |
| Go | [golang/go](https://github.com/golang/go/tree/d8a24c1c9c551029d7e96bede05c9824b3d5a9aa) `d8a24c1c9c551029d7e96bede05c9824b3d5a9aa` | `src/cmd/go/internal/{test,vet,work}`, `src/{context,errors,io}`, `doc/go_spec.html#Close`. |
| Rust Reference | [rust-lang/reference](https://github.com/rust-lang/reference/tree/e88e83147c199adbf35ebf3619278fb20d310037) `e88e83147c199adbf35ebf3619278fb20d310037` | `src/{behavior-considered-undefined,destructors,expressions/operator-expr}.md`. |
| Rust core | [rust-lang/rust](https://github.com/rust-lang/rust/tree/e90710c986f0362715e1d2c65008dccd01374166) `e90710c986f0362715e1d2c65008dccd01374166` | `library/core/src/{result,iter/traits/iterator}.rs`. |
| ECMAScript | [tc39/ecma262](https://github.com/tc39/ecma262/tree/db75a09a00ea648ad4e66657162e7b43f21922f8) `db75a09a00ea648ad4e66657162e7b43f21922f8` | `spec.html`: Number, Array constructor, OrdinaryCallBindThis and Promise objects. |

## Refresh a source

Compare only the listed paths on the upstream default branch unless the table specifies a branch. For example, after fetching the Google guide in its own checkout:

```sh
git diff c0dac57f2c52b7ddd228d5ffdf4040436f4d8880 origin/gh-pages -- cppguide.md
```

Review all affected sections before advancing a shared revision. For Python, also check the new release branch when the published documentation changes versions. Every cited source has a Git revision.
