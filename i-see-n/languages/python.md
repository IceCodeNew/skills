Load friendly-python (psiace); for Pydantic add pydantic (pydantic/skills). In dev load modern-python (tob).
Review pyproject.toml/lockfiles statically; no PATH shims.

Check minimum-version syntax and the service interpreter, including inline scripts.

Atomic: write/close sibling `mkstemp`. Overwrite: `os.replace` only. No-clobber: `os.link`, then unlink temp.
