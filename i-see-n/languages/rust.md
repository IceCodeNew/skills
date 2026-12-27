# Rust

Applies only to Rust source or `Cargo.toml`.

- **Fast**: `fast-rust` (`psiace`).
- **Deep (review only)**: `rust-review` (`tob` — `unsafe`, FFI, concurrency, untrusted panics); keep in main thread as orchestrator and delegate only independent checks a child's tools can finish within concurrency limits.
