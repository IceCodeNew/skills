# Python

Applies only to Python source, `pyproject.toml`, or Python tooling.

- **Fast skills**: `friendly-python` (`psiace`); `pydantic` (Pydantic; `pydantic/skills`); `modern-python` (Python tooling/config; `tob` — development only; in review, audit `pyproject.toml` and lockfiles statically without PATH shims).
- **Runtime pitfalls**: on macOS, `ProcessPoolExecutor` (`spawn`) cannot unpickle worker functions defined in `<stdin>` scripts — put workers in an importable `.py` module. Publish output files atomically via a temporary sibling plus `os.replace` (or `os.link`/`os.unlink` when refusing to overwrite).
