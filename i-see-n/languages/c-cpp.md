# C / C++

Applies only when the task involves C or C++ source, C/C++ build or sanitizer configs, or Safe C / Safe C++ (`safecc`, `safec++`, `-fsafe-c`, `-fsafe-cxx`).

## Safe C / Safe C++

- **Development and error fixing**: for Safe C/C++ porting or `safecc`/`safec++` diagnostics, load `safe-c` (C) or `safe-cxx` (C++) from plugin `safe-c@safe-c-project` (upstream `https://github.com/safe-c-project/safe-c-skill`); get user approval before installing if missing. Follow the skill's mode prompt — if unanswered, default to read-only Assess and stop (except explicit requests to fix compiler errors). Never silence diagnostics with `__unsafe` or compiler-flag relaxation.
- **Review (static only)**: never invoke `safecc`, `safec++`, or project tests during read-only review. Flag `__unsafe` misuse, annotation/bounds/span mismatches, and compiler-flag relaxation statically.
