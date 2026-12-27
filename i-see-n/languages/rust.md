# Rust

Applies only to Rust source or `Cargo.toml`.

- **Fast**: `fast-rust` (`psiace`).
- **Concurrency, state, and dispatch**: check lock scope across `.await`, blocking I/O on async executors, cancellation or drop safety between state updates and persistence, feature-flag parity (`--all-features` / `--no-default-features`), and trait or macro dynamic dispatch before trusting static dead-code flags.
- **Deep (review only)**: `rust-review` (`tob` — `unsafe`, FFI, concurrency, untrusted panics); keep in main thread as orchestrator and delegate only independent checks a child's tools can finish within concurrency limits.
