# Shell and build scripts

Applies only to shell scripts (`*.sh`, `bash`, `zsh`), Makefiles, Ninja/CMake files, or CI build/test scripts.

- **Shell**: use `set -o pipefail` so pipeline errors surface, `while IFS= read -r` for spaces/backslashes, and `"${VAR}:suffix"` in `zsh` so `:r`/`:t`/`:h` are not parsed as modifiers.
- **Build metadata & escapes**: compile test helpers from real build metadata (`flags.make`/`link.txt` or `build.ninja` + `CMakeFiles/rules.ninja`) so sanitizer flags match; fail clearly if absent. Decode Ninja escapes (`$$`, `$ `, `$:`) before POSIX splitting and honor double-quote escapes (`\"`, `\\`, `\$`, `` \` ``); test paths with spaces and `$`. Isolate fixtures from host config (`GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM=1`).
