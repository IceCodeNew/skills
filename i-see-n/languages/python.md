Flag swallowed errors. Load friendly-python (psiace); for Pydantic add pydantic (pydantic/skills). In dev load modern-python (tob).
Review pyproject.toml/lockfiles statically; no PATH shims.

`spawn`: importable top-level workers; `__main__` guards startup only.

Atomic: write/close sibling `tempfile.mkstemp` file; `os.replace` or no-clobber `os.link` then `os.unlink` temp.
