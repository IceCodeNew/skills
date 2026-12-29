# SEI CERT C/C++

Review statically. Safe C/C++ only (`safecc`, `safec++`, `-fsafe-c`, `-fsafe-cxx`): flag `__unsafe` misuse, annotation/bounds/span mismatches and weaker flags. Safe dev: load `safe-c`/`safe-cxx` (safe-c-project/safe-c-skill). Follow mode prompt; unanswered: Assess read-only; stop unless explicitly fixing errors. Fix causes. Avoid `[&]` on mutated locals under `-fsafe-cxx`.

- Guard unsigned a-b with a>=b, signed sentinel overflow and find/rfind npos before math. Widen flat indices/offsets to size_t; check overflow.
- Use unsigned char bytes for ctype. Full numeric fields: check success and end (C++17: from_chars).
- Check dangling/invalidated views, mutable aliases and same-initializer post-move reads. Copy getenv before reuse.
- Avoid loop reserve increments and aliased span swaps. Check range-for owners (esp. pre-C++23). Match include case. Check ofstream after close.
- Check NaN/±0/±inf/subnormals and strict weak ordering even under fast-math. Dev: test these and byte/int limits with enabled ASan/UBSan/Clang `-fsanitize=integer`.
