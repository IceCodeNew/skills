# Shell and build scripts

Applies only when the task involves shell scripts (`*.sh`, `bash`, `zsh`), Makefiles, Ninja or CMake files, or CI build and test scripts.

## Pitfalls and self-checks

- **Shell safety**: enable `set -o pipefail` whenever command pipelines feed later checks so upstream exit codes are not masked. Use `while IFS= read -r` to preserve spaces and backslashes. In `zsh`, brace variables before colons (`"${VAR}:suffix"`) so `:r`, `:t`, or `:h` are not parsed as history modifiers.
- **Generator-independent build metadata**: test harnesses that compile helper binaries must not assume Makefile-only metadata (`flags.make`, `link.txt`) or hardcode compiler flags that omit build-tree sanitizer options (`-fsanitize=...`). Read the compiler, flags, defines, and includes from actual build-tree metadata (such as `flags.make` or `build.ninja` + `CMakeFiles/rules.ninja`), and fail clearly if metadata is absent.
- **Escape decoding and unusual paths**: when parsing generated build files such as `build.ninja`, decode generator escapes (`$$`, `$ `, `$:`) before POSIX shell word splitting and honor POSIX double-quote escapes (`\"`, `\\`, `\$`, `` \` ``). Validate against build paths containing both spaces and literal `$`.
- **Host environment isolation**: isolate fixture and test commands from host global and system configuration (such as `GIT_CONFIG_GLOBAL=/dev/null` and `GIT_CONFIG_NOSYSTEM=1`) so user dotfiles cannot fail or skew runs.
