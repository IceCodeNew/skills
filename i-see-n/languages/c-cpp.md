# C / C++

Applies only to C/C++ source, C/C++ build or sanitizer configs, or Safe C/C++ (`safecc`, `safec++`, `-fsafe-c`, `-fsafe-cxx`).
In review mode, keep all checks below static (do not compile or execute code).

## Safe C/C++

- **Development and error fixes**: load `safe-c` or `safe-cxx` from `safe-c@safe-c-project` (`https://github.com/safe-c-project/safe-c-skill`); ask before installing.
  - Follow its mode prompt — default to read-only Assess and stop if unanswered (except explicit error-fix requests). Fix root causes instead of silencing errors with `__unsafe` or relaxed flags.
- **Review**: flag `__unsafe` misuse, annotation/bounds/span mismatches, and compiler-flag relaxation.

## Memory, arithmetic, and portability

- **Integer and index bounds**: guard `a >= b` before unsigned subtraction, prevent signed overflow on sentinel arithmetic, check `find`/`rfind` against `npos` before arithmetic, and widen flat index or buffer offsets to `std::size_t`.
- **Parsing and case**: avoid passing signed `char` directly to locale-bound `<cctype>` helpers (`std::tolower`/`std::toupper`, UB on negative values); validate full spans with `std::from_chars` instead of `std::atoi`.
- **Floating point**: keep comparators strict-weak-ordered and verify behavior on `NaN`, `±0`, `±inf`, and subnormals (especially under fast-math flags).
- **Lifetimes and views**: do not return or store borrowed views (`std::string_view`, `std::span`) that can dangle or alias mutated storage; never read moved-from values in the same initializer; copy `std::getenv` results before reuse.
- **Containers and Safe C++ pitfalls**: avoid `vec.reserve(vec.size() + delta)` inside loops (quadratic on libstdc++), `std::swap` on aliased `std::span`, and `[&]` captures over mutated locals under `-fsafe-cxx`.
- **I/O and portability**: call `std::ofstream::close()` before checking stream status, match `#include` case to disk for Linux, and avoid range-for temporary lifetime extensions on older compilers.
- **Sanitizers (development)**: test boundary bytes, integer extremes, and special floats under enabled sanitizers (ASan/UBSan, plus `-fsanitize=integer` on Clang).
