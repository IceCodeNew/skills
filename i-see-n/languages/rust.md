# Rust

Applies only when the task involves Rust source or `Cargo.toml`.

## Skills

- **Fast**: `fast-rust` (`psiace`).
- **Deep (review only)**: `rust-review` (`tob` — Rust `unsafe`, FFI, concurrency, or untrusted panics).

## Execution notes

- Keep `rust-review` in the main thread as the orchestrator; delegate only independent checks a child's tools can finish within concurrency limits.
