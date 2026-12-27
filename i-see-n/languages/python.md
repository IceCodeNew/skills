# Python

Applies only when the task involves Python source, `pyproject.toml`, or Python tooling.

## Skills

- **Fast**: `friendly-python` (`psiace`); `pydantic` (Pydantic; `pydantic/skills`); `modern-python` (`tob` — development mode only; in read-only review, audit Python tooling and config statically against `pyproject.toml` and lockfiles without activating PATH shims).

## Pitfalls and self-checks

- **Multiprocessing on macOS**: `ProcessPoolExecutor` defaults to `spawn` and cannot unpickle functions defined in a stdin heredoc (`python3 - <<'PY'`); place worker entry points in a `.py` file.
- **Atomic file publish**: use `os.link` followed by `os.unlink` to preserve no-overwrite semantics, or `os.replace` when overwrite is allowed, rather than writing directly to the final path.
