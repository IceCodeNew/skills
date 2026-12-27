# Shell and build scripts

Applies only to shell scripts (`*.sh`, `bash`, `zsh`), Makefiles, Ninja/CMake files, or CI build/test scripts.

- **Shell**: use `set -o pipefail` so pipeline errors surface (and avoid `grep -q` with `pipefail` on large streams, where SIGPIPE flips a match into exit 141), `while IFS= read -r` for spaces and backslashes, and `"${VAR}:suffix"` in `zsh` so `:r`/`:t`/`:h` are not parsed as modifiers.
- **Build metadata and isolation**: derive helper compile flags from real build metadata (such as CMake/Ninja flag tables) rather than hardcoded flags so sanitizer and target flags match, failing clearly if absent. Decode build-system escapes (such as Ninja `$` escapes) before POSIX shell splitting, and honor double-quote escapes. Isolate git fixtures from host config (`GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM=1`). In development, test paths containing spaces and `$` (in review, check statically without building or running tests).
