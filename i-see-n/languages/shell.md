# Shell and build scripts

Applies only to shell scripts (`*.sh`, `bash`, `zsh`), Makefiles, Ninja/CMake files, or CI build/test scripts.

- **Shell**: use `set -o pipefail` so pipeline errors surface (and avoid `grep -q` with `pipefail` on large streams, where SIGPIPE flips a match into exit 141), `while IFS= read -r` for spaces and backslashes, and `"${VAR}:suffix"` in `zsh` so `:r`/`:t`/`:h` are not parsed as modifiers.
- **Build scripts and isolation**: when parsing build-system command lines (Make, Ninja, CMake), decode the build tool's own escapes (such as `$`) before POSIX shell splitting. Isolate Git test fixtures from host config (`GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM=1`). In development, test paths containing spaces and special shell characters (in review, check statically without building or running tests).
