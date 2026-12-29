Flag swallowed errors. Load friendly-python (psiace); for Pydantic add pydantic (pydantic/skills). In dev load modern-python (tob).
Review pyproject.toml/lockfiles statically; no PATH shims.

`spawn`: importable top-level workers; `__main__` guards startup only.

Atomic: write/close sibling `mkstemp`. Overwrite: `os.replace` only. No-clobber: `os.link`, then unlink temp.
