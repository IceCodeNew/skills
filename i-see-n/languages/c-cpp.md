# C / C++

Applies only when the task involves C or C++ source, C/C++ build or sanitizer configs, or Safe C / Safe C++ (`safecc`, `safec++`, `-fsafe-c`, `-fsafe-cxx`).

## Safe C / Safe C++

- **Development and error fixing**: for Safe C/C++ porting or `safecc`/`safec++` diagnostics, load `safe-c` (C) or `safe-cxx` (C++) from plugin `safe-c@safe-c-project` (upstream `https://github.com/safe-c-project/safe-c-skill`); get user approval before installing if missing. Follow the skill's mode prompt — if unanswered, default to read-only Assess and stop (except explicit requests to fix compiler errors). Never silence diagnostics with `__unsafe` or compiler-flag relaxation.
- **Review (static only)**: never invoke `safecc`, `safec++`, or project tests during read-only review. Flag `__unsafe` misuse, annotation/bounds/span mismatches, and compiler-flag relaxation statically.

## Pitfalls and self-checks

- **Integer and character bounds**: under `-fsanitize=integer` (often enabled alongside ASan), unsigned subtraction wraps fatally — guard `a >= b` before `a - b` (especially control bytes `< 32`). Clamp upper-bound sentinels (such as `maxDist + 1`) against `INT_MAX` to prevent signed overflow. Check `find`/`rfind` results against `npos` before arithmetic or indexing. Widen flat CSR or buffer offsets to `std::size_t` to avoid 32-bit wrap.
- **String and number parsing**: avoid locale-dependent `std::tolower` and `std::toupper` (slow on hot paths and UB on negative signed `char`); use unsigned ASCII folding helpers. Use `std::from_chars` with full-span validation instead of `std::atoi`, which swallows errors and overflows.
- **Floating-point ordering**: never break ties with `a != b` or `a == b`; use strict weak ordering (`a > b` / `b > a`) and verify total partitioning over `NaN`, `±0`, `±inf`, and subnormals under `-ffast-math -fno-finite-math-only` so `NaN` entries are neither dropped nor mispositioned.
- **Containers, lifetimes, and spans**: never call `vec.reserve(vec.size() + delta)` inside a per-item append loop (triggers quadratic reallocation on libstdc++); reserve once upfront or rely on amortized growth. Never read a moved-from container in the same expression or initializer list (`Foo{ std::move(v), v.size() }`). Copy `std::getenv` results into `std::string` before later calls can invalidate the pointer. Avoid `std::swap` on two `std::span` views over one buffer and reference-capturing `[&]` lambdas over mutated locals when targeting `-fsafe-cxx`.
- **Stream I/O**: call `close()` explicitly on `std::ofstream` before checking stream status so close-time flush failures are not missed.
- **Portability and sanitizers**: match `#include` casing to the exact filename on disk (case-insensitive macOS hides mismatches that fail on Linux). Avoid relying on C++23 P2718 range-for temporary lifetime extension on older GCC. Run sanitizer checks (`address,undefined,integer` with `-fno-sanitize-recover=all`) covering bytes `0..255`, `INT_MIN`/`0`/`INT_MAX`, and special floats before finishing.
