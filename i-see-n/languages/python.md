# Python

Applies only to Python source, `pyproject.toml`, or Python tooling.

- **Fast skills**: `friendly-python` (`psiace`); `pydantic` (`pydantic/skills`); `modern-python` (`tob` — dev only; in review, audit `pyproject.toml`/lockfiles statically without PATH shims).
- **Pitfalls**: on macOS, `ProcessPoolExecutor` (`spawn`) cannot unpickle functions from stdin heredocs — put workers in a `.py` file. Publish atomically via `.partial` + `os.link`/`os.unlink` (no-overwrite) or `os.replace`.
