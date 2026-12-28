# LLVM style; SEI CERT C/C++

Static review only. Safe C/C++ (`safecc`, `safec++`, `-fsafe-c`, `-fsafe-cxx`): flag `__unsafe` misuse, annotation/bounds/span mismatches and weaker flags. Load `safe-c`/`safe-cxx` (safe-c-project/safe-c-skill) in development. Follow mode prompt; unanswered: Assess read-only and stop unless explicitly fixing errors. Fix causes. Avoid `[&]` on mutated locals under `-fsafe-cxx`.

- Guard unsigned a-b with a>=b, signed sentinel overflow and find/rfind npos before math. Widen flat indices/offsets to size_t; check overflow.
- Use unsigned char bytes for ctype. Require full parses (C++17+: from_chars success and end).
- Prevent dangling/invalidated views and same-initializer post-move reads. Copy getenv before reuse.
- Avoid incremental loop reserve, aliased span swaps and pre-C++23 range-for temporary dependencies. Match include case. Check ofstream after close.
- Check strict weak ordering even with fast-math. Dev: test byte/integer limits and NaN/±0/±inf/subnormals with ASan/UBSan and Clang `-fsanitize=integer`.
