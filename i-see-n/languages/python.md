# Python

Applies only to Python source, `pyproject.toml`, or Python tooling.

- **Fast skills**: load `friendly-python` (`psiace`), `pydantic` (`pydantic/skills`) when using Pydantic, and `modern-python` (`tob`, development only; in review audit `pyproject.toml` and lockfiles statically without PATH shims).
- **Multiprocessing (`spawn`)**: with `ProcessPoolExecutor` or `multiprocessing` under `spawn` (default on macOS and Windows), keep worker callables as importable top-level definitions (not lambdas, closures, or `<stdin>` scripts) guarded by `if __name__ == "__main__":`.
- **Atomic writes**: when atomic or no-clobber file updates are required, write a sibling temp file and publish via `os.replace` (or `os.link`/`os.unlink` to refuse overwriting).
