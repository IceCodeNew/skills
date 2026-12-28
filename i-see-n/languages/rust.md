# Rust

Applies only to Rust source or `Cargo.toml`.

- **Fast skills**: load `fast-rust` (`psiace`).
- **Async and state safety**: check lock scope across `.await`, blocking I/O on async executors, and cancellation or drop safety between state updates and persistence.
- **Features and dispatch**: verify feature-flag parity (`--all-features` / `--no-default-features`), and inspect trait or macro dynamic dispatch before trusting static dead-code flags.
- **Deep (review only)**: load `rust-review` (`tob`) for `unsafe`, FFI, concurrency, or untrusted panics; keep it in the main thread as orchestrator and delegate only independent checks a child's tools can finish.
