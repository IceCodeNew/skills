Shell only: Google Shell Style Guide (2 spaces) by dialect.

- Double-quote data; avoid `eval` and inline CI inputs. `while IFS= read -r s`; zsh: `"${v}:r"`.
- Check stage errors (`set -o pipefail` if supported); `grep -q` risks SIGPIPE.
- Decode Make/Ninja/CMake escapes before POSIX shell parsing, if used.
- Dev: test paths with spaces/globs. Git fixtures: `GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1`.
