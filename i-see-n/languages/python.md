# Python

Applies only to Python source, `pyproject.toml`, or Python tooling.

- **Fast skills**: `friendly-python` (`psiace`); `pydantic` (Pydantic; `pydantic/skills`); `modern-python` (Python tooling/config; `tob` — development only; in review, audit `pyproject.toml` and lockfiles statically without PATH shims).
- **Runtime pitfalls**: with `ProcessPoolExecutor` or `multiprocessing` under `spawn` (default on macOS and Windows), worker callables must be importable top-level definitions (not lambdas, closures, or `<stdin>` scripts) and guarded by `if __name__ == "__main__":`. When atomic or no-clobber file updates are required, write a sibling temporary file and publish via `os.replace` (or `os.link`/`os.unlink` to refuse overwriting).
