# Updating i-see-n review sources

Open a comparison to see upstream changes since the last review. Use the [deep checklist](../i-see-n/references/standards.md) for deep checks and the linked language files for fast and development checks. A change elsewhere in the repository needs no rule update.

| Compare baseline to branch | Upstream paths | Checks to revisit |
| --- | --- | --- |
| [cmu-sei/secure-coding-standards → main](https://github.com/cmu-sei/secure-coding-standards/compare/053d20aeb88287143db7d26d8e96b5dc675e4de7...main) | `content/4.sei-cert-c-coding-standard/03.rules`, `content/5.sei-cert-cpp-coding-standard/3.rules` | C/C++ · INT, ARR, MEM, EXP, ERR, CTR |
| [google/styleguide → gh-pages](https://github.com/google/styleguide/compare/c0dac57f2c52b7ddd228d5ffdf4040436f4d8880...gh-pages) | `cppguide.md`, `go/{guide,decisions,best-practices}.md`, `pyguide.md`, `shellguide.md`, `jsguide.md`, `tsguide.md` | C++ includes, conversions and overrides; Go errors and concurrency; Python defaults; Bash status and expansion; JS arrays; TS receivers and assertions |
| [python/cpython → 3.15](https://github.com/python/cpython/compare/7697aa0ba79735924861dd7ce00205f6c22b4535...3.15) | `Doc/library/{security_warnings,os,tempfile,multiprocessing}.rst`, `Doc/faq/programming.rst` | [Python fast](../i-see-n/languages/python.md): temporary file publication. Deep: imports, process startup, cleanup, defaults and closures |
| [golang/go → master](https://github.com/golang/go/compare/d8a24c1c9c551029d7e96bede05c9824b3d5a9aa...master) | `src/cmd/go/internal/{test,vet,work}`, `src/{errors,context,io}`, `doc/go_spec.html` (Close) | [Go development](../i-see-n/languages/go.md): vet, test and race flags. Deep: errors, cancellation, partial I/O and channel closure |
| [rust-lang/reference → master](https://github.com/rust-lang/reference/compare/e88e83147c199adbf35ebf3619278fb20d310037...master) | `src/{behavior-considered-undefined,destructors,expressions/operator-expr}.md` | Rust aliasing, lifetime, drop order and narrowing casts |
| [rust-lang/rust → main](https://github.com/rust-lang/rust/compare/e90710c986f0362715e1d2c65008dccd01374166...main) | `library/core/src/{result,iter/traits/iterator}.rs` | Rust error loss through Result iteration, flatten and filter_map |
| [tc39/ecma262 → main](https://github.com/tc39/ecma262/compare/db75a09a00ea648ad4e66657162e7b43f21922f8...main) | `spec.html` (Number, Array, OrdinaryCallBindThis, Promise) | JS/TS numbers, arrays, callback receivers and promises |

## Refresh a baseline

1. The 40 characters before `...` in each link are the reviewed commit. Record the branch tip SHA before reviewing. If the comparison is truncated or the branch diverged, diff the two exact commits by path in an upstream clone. For example, in a Google style guide clone, set `baseline` from the link and `tip` to the fetched commit:

   ```sh
   git diff "$baseline" "$tip" -- shellguide.md
   ```

2. Check each affected rule against the target version and a valid counterexample. Keep project overrides. Add fast checks only for documented incidents. When Python’s `/3/` documentation moves to a new release, compare the old and new release commits directly and update the tracked branch.
3. After reviewing every listed path in a row, replace the baseline SHA in its link with the reviewed tip. If only some paths were reviewed, split the row or leave its baseline unchanged. For a source without Git history, compare dated page snapshots and record the URL, capture time and content digest instead.
