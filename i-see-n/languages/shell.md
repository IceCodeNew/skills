# Shell and build scripts

Applies only to shell scripts (`*.sh`, `bash`, `zsh`), Makefiles, Ninja/CMake files, or CI build/test scripts.

- **Pipelines**: enable `set -o pipefail` so pipeline errors surface, and avoid `grep -q` with `pipefail` on large streams (SIGPIPE flips a match into exit 141).
- **Quoting and variables**: use `while IFS= read -r` to preserve spaces and backslashes, and write `"${VAR}:suffix"` in `zsh` so `:r`/`:t`/`:h` are not parsed as modifiers.
- **Build command parsing**: when parsing Make, Ninja, or CMake command lines, decode the build tool's own escapes (such as `$`) before POSIX shell splitting.
- **Test fixtures**: isolate Git fixtures from host config (`GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM=1`), and test paths containing spaces and special shell characters during development.
