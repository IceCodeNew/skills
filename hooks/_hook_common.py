"""Shared Bash AST parsing, guardrail threat model, and hook protocol.

Guardrail boundary and threat model:
- Purpose: accident-prevention PreToolUse guardrails for cooperative coding agents
  (`block-rm`, `protected-branches`, `require-tmux`).
- In scope: Bash/POSIX shell parsing via `tree-sitter-bash` (failing closed on syntax
  errors), common wrappers (`env`, `sudo`, `xargs`, `command`, `builtin`, `nohup`,
  `setsid`, `nice`, `timeout`, `time`, `exec`, `coproc`, `busybox`, `toybox`,
  `corepack`), nested shells (`sh`/`bash`/`zsh`/`dash`/`ksh`/`fish -c`), `find -exec` /
  `-execdir`, package-runner exec/run commands (`npm`/`npx`/`pnpm`/`pnpx`/`bun`/`bunx`/
  `yarn`), multiline `$(...)`/backtick/process-substitution/unquoted-heredoc expansions,
  dynamic command names (`$CMD`, globs/braces, `eval`, `source`, `.`), wrapper/shell
  directory changes before `git push` or `gh` merges, and dangerous inline Git/GitHub/
  shell/package-runner config or environment overrides.
- Explicit non-goals (out of scope): acting as an adversarial security sandbox against
  hostile agents, arbitrary scripting runtimes (`python3 -c`, `node -e`, etc.), or
  obscure shell-dialect arithmetic/expansion exploits (`ksh93`/`zsh` `matheval()`,
  built-in integer-variable math tricks, or zsh parameter-flag quirks). Real isolation
  belongs in OS sandboxes or containers.
"""

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import tree_sitter
import tree_sitter_bash

_BASH_LANGUAGE = tree_sitter.Language(tree_sitter_bash.language())
_BASH_PARSER = tree_sitter.Parser(_BASH_LANGUAGE)

WRAPPER_VALUE_FLAGS = {
    "sudo": {
        "-u", "-g", "-h", "-p", "-D", "-C", "-T",
        "--user", "--group", "--host", "--prompt", "--chdir", "--close-from", "--command-timeout",
    },
    "env": {"-u", "-C", "--unset", "--chdir"},
    "xargs": {
        "-n", "-P", "-I", "-L", "-E", "-d", "-s", "-a",
        "--max-args", "--max-procs", "--delimiter", "--arg-file",
    },
    "timeout": {"-s", "-k", "--signal", "--kill-after"},
    "exec": {"-a"},
    "nice": {"-n", "--adjustment"},
    "time": {"-o", "-f", "--output", "--format"},
}
# GNU xargs long options whose argument is optional and only accepted via `=value`.
WRAPPER_OPT_VALUE_FLAGS = {
    "xargs": {"--replace", "--eof", "--max-lines"},
}
WRAPPER_BOOL_FLAGS = {
    # Omit sudo -s/-i/--login because shell-mode sudo re-parses arguments through $SHELL -c.
    "sudo": {
        "-n", "-E", "-H", "-P", "-S", "-A", "-b", "-k", "-K", "-l", "-v",
        "--non-interactive", "--preserve-env", "--set-home",
    },
    "env": {"-i", "-0", "--ignore-environment", "--null"},
    "command": {"-p", "-v", "-V"},
    "xargs": {
        "-0", "-r", "-t", "-p", "-x",
        "--null", "--no-run-if-empty", "--verbose", "--interactive",
    },
    "timeout": {"-v", "--foreground", "--preserve-status", "--verbose"},
    "exec": {"-c", "-l"},
    "time": {"-p", "-v", "--portability", "--verbose"},
}
WRAPPER_CHDIR_FLAGS = {
    "env": {"-C", "--chdir"},
    "sudo": {"-D", "--chdir"},
}
WRAPPERS = {
    *WRAPPER_VALUE_FLAGS, "command", "builtin", "nohup", "setsid", "coproc",
    "busybox", "toybox", "noglob", "nocorrect",
}
COREPACK_DELEGATES = {"npm", "npx", "pnpm", "pnpx", "yarn", "yarnpkg"}
SHELL_LANGUAGES = {"shell", "sh", "bash", "zsh", "dash", "ksh", "fish"}
SAFE_SCRIPT_LANGUAGES = {"python", "javascript", "typescript"}
POSIX_SHELLS = {"bash", "sh", "dash", "zsh", "ksh"}
BLOCKED_SHELL_BUILTINS = {"eval", "source", "."}
XARGS_BLOCKED_TARGETS = {
    "git", "gh", "curl", "wget", "find", *POSIX_SHELLS, "fish",
    "corepack", "npm", "pnpm", "pnpx", "bun", "yarn", "yarnpkg", "npx", "bunx",
    "vite", "uvicorn", "next", "nuxt", "astro", "fastapi",
}
SHELL_VALUE_OPTIONS = {"-o", "+o", "-O", "+O", "--rcfile", "--init-file"}
FISH_VALUE_OPTIONS = {"-f", "--features", "-d", "--debug", "-o", "--debug-output", "-p", "--profile", "--profile-startup"}
GIT_GLOBAL_VALUE_OPTS = {
    "-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix",
    "--config-env", "--attr-source", "--shallow-file",
}
GIT_GLOBAL_BOOL_OPTS = {
    "-v", "--version", "-h", "--help", "-p", "--paginate", "-P", "--no-pager",
    "--no-replace-objects", "--no-lazy-fetch", "--no-optional-locks", "--no-advice",
    "--bare", "--literal-pathspecs", "--glob-pathspecs", "--noglob-pathspecs",
    "--icase-pathspecs", "--html-path", "--man-path", "--info-path",
}
GIT_SUBTREE_VALUE_OPTS = {"-P", "--prefix", "-m", "--message", "-b", "--branch", "--onto", "--annotate"}
GH_VALUE_OPTS = {"-R", "--repo", "--hostname"}
FIND_VALUE_PREDICATES = {
    "-name", "-iname", "-path", "-ipath", "-wholename", "-iwholename", "-regex", "-iregex",
    "-maxdepth", "-mindepth", "-type", "-size", "-mtime", "-mmin", "-ctime", "-atime",
    "-newer", "-perm", "-user", "-group",
}

PKG_RUNNERS = {"npm", "pnpm", "bun", "yarn", "yarnpkg"}
PKG_RUN_SUBCOMMANDS = {
    "run", "run-", "run-s", "run-sc", "run-scr", "run-scri", "run-scrip", "run-script", "rum", "ur", "urn",
}
PKG_EXEC_SUBCOMMANDS = {"exec", "exe", "x", "dlx"}
PNPM_BUILTIN_SUBCOMMANDS = {
    "access", "init", "add", "edit", "install", "i", "install-test", "it",
    "update", "up", "upgrade", "outdated", "audit", "change", "version", "lane",
    "bugs", "issues", "list", "ls", "ll", "la", "licenses", "licences", "fund",
    "why", "view", "info", "show", "v", "sbom", "whoami", "deprecate", "undeprecate",
    "unpublish", "star", "unstar", "stars", "dist-tag", "dist-tags", "ping", "doctor",
    "search", "s", "se", "find", "rebuild", "rb", "pack", "publish", "stage",
    "remove", "uninstall", "rm", "un", "uni", "patch", "patch-commit", "patch-remove",
    "peers", "set-script", "ss", "test", "t", "tst", "run", "run-script",
    "tasks", "pipeline", "create", "completion", "start", "stop", "restart",
    "find-hash", "runtime", "rt", "env", "shim", "bin", "clean", "purge",
    "ci", "clean-install", "ic", "install-clean", "root", "prefix", "config", "c",
    "get", "set", "pkg", "pack-app", "store", "cache", "catalog", "cat-file",
    "cat-index", "ignored-builds", "approve-builds", "permissions", "approve",
    "link", "ln", "import", "dedupe", "deploy", "prune", "fetch", "unlink", "dislink",
    "docs", "home", "repo", "self-update", "setup", "login", "adduser", "team",
    "owner", "owners", "logout", "profile", "token", "help", "pm",
}
NPM_BOOL_VALUES = {"true", "false", "null", "always"}
PKG_DANGEROUS_CLI_OPTIONS = {
    "scriptshell", "shell", "shellemulator", "userconfig", "globalconfig",
    "editor", "browser", "viewer", "onloadscript", "npmrcauthfile", "envfile",
}
PKG_CHDIR_FLAGS_BY_RUNNER = {
    "npm": {"--prefix", "-C"},
    "npx": {"--prefix", "-C"},
    "pnpm": {"-C", "--dir"},
    "pnpx": {"-C", "--dir"},
    "bun": {"--cwd"},
    "bunx": {"--cwd"},
    "yarn": {"--cwd"},
}
# Flags that unconditionally consume a separate positional token in `bun exec`.
BUN_EXEC_VALUE_FLAGS = {
    "--cwd", "--env-file", "-r", "--preload", "--require", "--import",
    "--watch-kill-signal", "--cpu-prof-name", "--cpu-prof-dir", "--cpu-prof-interval",
}
PKG_VALUE_FLAGS_BY_RUNNER = {
    "npm": {
        "--prefix", "-C", "--workspace", "-w", "--cache", "--registry", "--loglevel",
        "--omit", "--include", "--tag", "--access", "--otp", "--scope",
        "--ca", "--cafile", "--proxy", "--https-proxy", "--noproxy", "--location",
        "--os", "--cpu", "--libc", "--audit-level", "--depth", "--install-strategy",
        "--before", "--min-release-age", "--user-agent", "--fetch-retries",
        "--fetch-retry-factor", "--fetch-retry-mintimeout", "--fetch-retry-maxtimeout",
        "--fetch-timeout", "--maxsockets",
    },
    "npx": {
        "--prefix", "-C", "--workspace", "-w", "--cache", "--registry", "--loglevel",
        "--omit", "--include", "--tag", "--access", "--otp", "--scope",
        "--ca", "--cafile", "--proxy", "--https-proxy", "--noproxy", "--location",
        "--os", "--cpu", "--libc", "--audit-level", "--depth", "--install-strategy",
        "--before", "--min-release-age", "--user-agent", "--fetch-retries",
        "--fetch-retry-factor", "--fetch-retry-mintimeout", "--fetch-retry-maxtimeout",
        "--fetch-timeout", "--maxsockets", "-p", "--package", "-c", "--call",
    },
    "pnpm": {
        "--dir", "-C", "--filter", "-F", "--filter-prod", "--reporter", "--loglevel",
        "--config", "--env-file", "--store-dir", "--state-dir", "--cache-dir",
        "--modules-dir", "--virtual-store-dir", "--lockfile-dir", "--global-dir", "--global-bin-dir",
        "--hoist-pattern", "--public-hoist-pattern",
        "--registry", "--https-proxy", "--http-proxy", "--no-proxy", "--workspace-packages",
        "--test-pattern", "--changed-files-ignore-pattern", "--workspace-concurrency",
    },
    "pnpx": {
        "--dir", "-C", "--filter", "-F", "--filter-prod", "--reporter", "--loglevel",
        "--config", "--env-file", "--store-dir", "--state-dir", "--cache-dir",
        "--modules-dir", "--virtual-store-dir", "--lockfile-dir", "--global-dir", "--global-bin-dir",
        "--hoist-pattern", "--public-hoist-pattern",
        "--registry", "--https-proxy", "--http-proxy", "--no-proxy", "--workspace-packages",
        "--test-pattern", "--changed-files-ignore-pattern", "--workspace-concurrency", "--package",
    },
    # Only bun flags that unconditionally consume a separate positional token belong here.
    "bun": {
        "--cwd", "--env-file", "-r", "--preload", "--require", "--import",
        "--elide-lines", "-F", "--filter", "--shell", "--watch-kill-signal",
        "--cpu-prof-name", "--cpu-prof-dir", "--cpu-prof-interval",
        "--conditions", "--tsconfig-override", "--define", "--loader",
        "--jsx-factory", "--jsx-fragment", "--jsx-import-source", "--jsx-runtime",
        "--main-fields", "--extension-order", "--port", "--origin",
    },
    "bunx": {"--cwd", "--env-file", "-p", "--package", "--registry", "--ca", "--cafile", "--minimum-release-age"},
    "yarn": {"--cwd"},
}
_PNPM_BOOL_FLAGS = {
    "-s", "--silent", "-q", "--quiet", "-v", "--version", "-h", "--help",
    "-w", "--workspace-root", "-r", "--recursive", "--parallel", "--stream",
    "--if-present", "-y", "--yes", "--offline", "--no-offline", "--prefer-offline", "--no-prefer-offline",
    "-c", "--shell-mode", "-D", "--save-dev", "-P", "--save-prod", "-O", "--save-optional",
    "--save-peer", "-E", "--save-exact", "-g", "--global", "--color", "--no-color",
    "--progress", "--no-progress", "--aggregate-output", "--use-stderr", "--ignore-workspace",
    "--sort", "--no-sort", "--reverse", "--fail-if-no-match", "--no-fail-if-no-match",
    "--include-workspace-root", "--no-include-workspace-root", "--bail", "--no-bail",
    "--lockfile", "--no-lockfile", "--frozen-lockfile", "--no-frozen-lockfile",
    "--prefer-frozen-lockfile", "--no-prefer-frozen-lockfile", "--lockfile-only", "--fix-lockfile",
    "--ignore-scripts", "--no-ignore-scripts", "--ignore-pnpmfile",
    "--optional", "--no-optional", "--ignore-manifest-check", "--auto-dedupe", "--no-auto-dedupe",
    "--merge-git-branch-lockfiles", "--trust-lockfile", "--no-trust-lockfile", "--update-checksums",
    "--strict-peer-dependencies", "--no-strict-peer-dependencies",
    "--auto-install-peers", "--no-auto-install-peers", "--dedupe-peer-dependents", "--no-dedupe-peer-dependents",
    "--resolution-only", "--use-store-server", "--verify-store-integrity",
    "--side-effects-cache", "--no-side-effects-cache", "--link-workspace-packages",
    "--shared-workspace-lockfile", "--save-workspace-protocol", "--workspace",
    "--json", "--long", "--parseable", "--verbose",
    "--dry-run", "--force", "-f", "--no-runtime", "--frozen-store", "--no-frozen-store",
    "--prod", "--dev", "--hoist", "--no-hoist", "--shamefully-hoist",
}
PKG_BOOL_FLAGS_BY_RUNNER = {
    "npm": {
        "-s", "--silent", "-q", "--quiet", "-v", "--version", "-h", "--help",
        "--if-present", "--workspaces", "--ws", "--no-color", "--color",
        "-y", "--yes", "--no", "--offline", "--prefer-offline", "--prefer-online",
        "--ignore-scripts", "--audit", "--fund", "--verbose",
        "-g", "--global", "-D", "--save-dev", "-P", "--save-prod", "-E", "--save-exact",
    },
    "npx": {
        "-s", "--silent", "-q", "--quiet", "-v", "--version", "-h", "--help",
        "--workspaces", "--ws", "--no-color", "--color", "-y", "--yes", "--no",
        "--no-install", "--offline", "--prefer-offline", "--prefer-online",
        "--ignore-scripts", "--audit", "--fund", "--verbose", "-g", "--global", "-D", "--save-dev",
    },
    "pnpm": _PNPM_BOOL_FLAGS,
    "pnpx": _PNPM_BOOL_FLAGS,
    "bun": {
        "-s", "--silent", "-v", "--version", "-h", "--help",
        "-b", "--bun", "--watch", "--hot", "--smol", "--no-install", "--verbose",
        "--ignore-scripts", "--trust", "-d", "-D", "--dev", "-g", "--global",
        "--production", "--frozen-lockfile", "--no-save", "--if-present",
        "--no-orphans", "--workspaces", "--parallel", "--sequential",
        "--no-exit-on-error", "--no-clear-screen", "--check", "--no-env-file",
        "--inspect", "--inspect-wait", "--inspect-brk",
    },
    "bunx": {
        "-s", "--silent", "-q", "--quiet", "-v", "--version", "-h", "--help",
        "-b", "--bun", "-y", "--yes", "--no-install", "--prefer-offline", "--prefer-latest",
        "--verbose", "--ignore-scripts", "--trust", "--use-system-ca", "--use-openssl-ca", "--use-bundled-ca",
        "-d", "-D", "--dev", "-g", "--global", "--no-env-file",
    },
    "yarn": {
        "-s", "--silent", "-q", "--quiet", "-v", "--version", "-h", "--help",
        "--offline", "--prefer-offline", "-D", "--dev", "-W", "--ignore-workspace-root-check",
        "--frozen-lockfile", "--immutable",
    },
}
NPX_RUNNERS = {"npx", "bunx", "pnpx"}
DIRECT_DEV_SERVERS = {"vite", "next", "nuxt", "astro", "fastapi"}

ENV_WILDCARD = "*"
ENV_EXEC_WILDCARD = "**"
SHELL_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\+?=")
GIT_DANGEROUS_ENV_EXACT = {
    "GIT_EXTERNAL_DIFF", "GIT_EXEC_PATH", "GIT_SEQUENCE_EDITOR", "GIT_EDITOR",
    "GIT_ASKPASS", "GIT_PROXY_COMMAND", "GIT_TEMPLATE_DIR", "HOME", "XDG_CONFIG_HOME",
}
GH_EXEC_ENV = {"GH_CONFIG_DIR", "HOME", "XDG_CONFIG_HOME"}
SHELL_ALWAYS_DANGEROUS_ENV = {
    "SHELLOPTS", "BASHOPTS", "BASH_ENV", "ZDOTDIR", "BASH_EXECUTION_STRING", "BASH_LOADABLES_PATH",
}
SHELL_TARGET_DANGEROUS_ENV = {"ENV", "HOME", "XDG_CONFIG_HOME"}
PKG_DANGEROUS_CONFIG_SUFFIXES = {"call", *PKG_DANGEROUS_CLI_OPTIONS}
PKG_DANGEROUS_ENV_EXACT = {"HOME", "XDG_CONFIG_HOME", "BUNFIG_PATH"}
GIT_SAFE_CONFIG_KEYS = {
    "core.quotepath", "core.autocrlf", "core.ignorecase", "core.filemode",
    "core.safecrlf", "core.eol", "core.symlinks", "core.longpaths",
    "core.precomposeunicode", "core.bare", "core.sparsecheckout",
    "core.excludesfile", "core.attributesfile", "init.defaultbranch",
    "safe.directory", "diff.algorithm", "diff.renames", "diff.colormoved",
    "diff.noprefix", "diff.mnemonicprefix", "diff.statgraphwidth",
    "merge.ff", "merge.conflictstyle", "gc.auto", "submodule.recurse",
    "http.sslverify", "http.version", "http.postbuffer", "http.lowspeedlimit",
    "http.lowspeedtime", "http.maxrequests", "http.followredirects",
    "index.threads", "protocol.version",
}
GIT_SAFE_CONFIG_PREFIXES = (
    "user.", "color.", "advice.", "status.", "log.", "grep.", "branch.",
    "tag.", "i18n.", "pack.", "checkout.", "pull.", "fetch.", "commit.",
    "rebase.", "rerere.", "format.", "column.",
)
DYNAMIC_NODE_TYPES = {
    "simple_expansion", "expansion", "command_substitution", "process_substitution", "arithmetic_expansion",
}
ANSI_C_SIMPLE_ESCAPES = {
    "a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n",
    "r": "\r", "t": "\t", "v": "\v", "\\": "\\", "'": "'", '"': '"', "?": "?",
}
DOUBLE_QUOTE_SPLIT_EXPANSION = re.compile(r"^\$\{(?:!)?[^}:/?#%]*\[@\]\}$|^\$\{@\}$")


class _Token(NamedTuple):
    word: str
    is_dynamic: bool
    may_split: bool
    has_meta: bool
    key_dynamic: bool


class PolicyError(Exception):
    """The operation cannot be checked safely."""


def canonical_pkg_runner(exe):
    """Map package-runner aliases (such as `yarnpkg`) to their canonical flag-table key."""
    return "yarn" if exe == "yarnpkg" else exe


def is_pkg_bool_flag(runner, flag, bool_flags):
    """Return True if flag is a known boolean option (including npm/npx `--no-*` negations)."""
    if flag in bool_flags:
        return True
    return runner in {"npm", "npx"} and flag.startswith("--no-") and ("--" + flag[5:]) in bool_flags


def step_pkg_option(runner, word, next_word, value_flags, bool_flags):
    """Return (step, matched) for one known package-runner option, or (0, False) if unknown."""
    if word in value_flags:
        return 2, True
    is_bool = is_pkg_bool_flag(runner, word, bool_flags)
    if is_bool or "=" in word:
        step = 2 if (runner in {"npm", "npx"} and is_bool and next_word in NPM_BOOL_VALUES) else 1
        return step, True
    return 0, False


def _is_pkg_chdir_flag(runner, word):
    flags = PKG_CHDIR_FLAGS_BY_RUNNER.get(canonical_pkg_runner(runner), ())
    if not flags:
        return False
    return (
        word in flags
        or any(word.startswith(opt + "=") for opt in flags if opt.startswith("--"))
        or any(len(opt) == 2 and word.startswith("-") and not word.startswith("--") and opt[1] in word[1:] for opt in flags)
    )


def _is_pnpm_shell_mode_flag(word):
    if word in {"-c", "--shell-mode"}:
        return True
    if word.startswith("--shell-mode="):
        return word.split("=", 1)[1].lower() not in {"false", "0", "no", ""}
    return word.startswith("-") and not word.startswith("--") and "c" in word[1:]


def _norm_pkg_opt_key(name):
    return name.lower().replace("-", "").replace("_", "")


def _check_pkg_dangerous_flag(runner, word, next_word=None):
    runner = canonical_pkg_runner(runner)
    if runner not in {"npm", "npx", "pnpm", "pnpx", "bun", "bunx"} or not word.startswith("--"):
        return
    if runner in {"bun", "bunx"}:
        if _norm_pkg_opt_key(word[2:].split("=", 1)[0]) == "envfile":
            raise PolicyError(f"Inline {runner} option {word} is not allowed")
        return
    if (
        runner in {"pnpm", "pnpx"}
        and word == "--config"
        and next_word
        and _norm_pkg_opt_key(next_word.split("=", 1)[0]) in PKG_DANGEROUS_CLI_OPTIONS
    ):
        raise PolicyError(f"Inline {runner} config option {next_word} is not allowed")
    raw_key = word[2:].split("=", 1)[0]
    if raw_key.lower().startswith("config."):
        raw_key = raw_key[7:]
    if raw_key.lower().startswith("no-"):
        raw_key = raw_key[3:]
    if _norm_pkg_opt_key(raw_key) in PKG_DANGEROUS_CLI_OPTIONS:
        raise PolicyError(f"Inline {runner} option {word} is not allowed")


def pkg_candidate_subcommands(runner, tokens, start_idx, is_word_tuple=True):
    """Return ordered unique candidate subcommand indices after package-runner flags from `start_idx`."""
    runner = canonical_pkg_runner(runner)
    value_flags = PKG_VALUE_FLAGS_BY_RUNNER.get(runner, set())
    bool_flags = PKG_BOOL_FLAGS_BY_RUNNER.get(runner, set())
    word_of = (lambda idx: tokens[idx][0]) if is_word_tuple else (lambda idx: tokens[idx])
    found = []
    visited = set()

    def walk(i):
        while i < len(tokens):
            if i in visited:
                return
            visited.add(i)
            word = word_of(i)
            if word == "--":
                if i + 1 < len(tokens) and (i + 1) not in found:
                    found.append(i + 1)
                return
            if not word.startswith("-"):
                if i not in found:
                    found.append(i)
                return
            next_word = word_of(i + 1) if i + 1 < len(tokens) else None
            step, matched = step_pkg_option(runner, word, next_word, value_flags, bool_flags)
            if matched:
                i += step
                continue
            walk(i + 1)
            if i + 1 < len(tokens) and not word_of(i + 1).startswith("-"):
                walk(i + 2)
            return

    walk(start_idx)
    return found


def pkg_exec_option_flags(runner, sub=None):
    """Return (value_flags, bool_flags) for package-runner exec/x/dlx/run invocations."""
    runner = canonical_pkg_runner(runner)
    if runner in {"npm", "npx"}:
        return PKG_VALUE_FLAGS_BY_RUNNER["npx"], PKG_BOOL_FLAGS_BY_RUNNER["npm"] | PKG_BOOL_FLAGS_BY_RUNNER["npx"]
    if runner == "bun" and sub == "run":
        return PKG_VALUE_FLAGS_BY_RUNNER["bun"], PKG_BOOL_FLAGS_BY_RUNNER["bun"]
    if runner in {"bun", "bunx"}:
        return PKG_VALUE_FLAGS_BY_RUNNER["bunx"], PKG_BOOL_FLAGS_BY_RUNNER["bun"] | PKG_BOOL_FLAGS_BY_RUNNER["bunx"]
    if runner in {"pnpm", "pnpx"}:
        extra_val = {"--package"} if (runner == "pnpx" or sub == "dlx") else set()
        return PKG_VALUE_FLAGS_BY_RUNNER["pnpm"] | extra_val, PKG_BOOL_FLAGS_BY_RUNNER["pnpm"]
    if runner == "yarn":
        extra_val = {"-p", "--package"} if sub == "dlx" else set()
        return PKG_VALUE_FLAGS_BY_RUNNER["yarn"] | extra_val, PKG_BOOL_FLAGS_BY_RUNNER["yarn"]
    return set(), set()


def shell_texts(payload):
    """Extract shell command strings from Bash or context-mode MCP execution tools."""
    tool, values = payload.get("tool_name", ""), payload.get("tool_input") or {}
    if not tool or tool == "Bash":
        command = values.get("command", "")
        if not isinstance(command, str):
            raise PolicyError("Bash command must be a string")
        return [command]
    if tool.endswith("__merge_pull_request"):
        return []
    if tool.endswith(("__ctx_execute", "__ctx_execute_file")):
        language, code = values.get("language"), values.get("code")
        if not isinstance(language, str) or not isinstance(code, str):
            raise PolicyError("ctx_execute requires literal language and code")
        normalized = language.strip().lower()
        if normalized in SHELL_LANGUAGES:
            return [code]
        if normalized in SAFE_SCRIPT_LANGUAGES:
            return []
        raise PolicyError(f"Unsupported ctx_execute language: {language}")
    if tool.endswith(("__ctx_batch", "__ctx_batch_execute")):
        batch = values.get("commands")
        if not isinstance(batch, list):
            raise PolicyError("ctx_batch requires a list of literal shell commands")
        extracted = []
        for item in batch:
            cmd = item if isinstance(item, str) else item.get("command") if isinstance(item, dict) else None
            if not isinstance(cmd, str):
                raise PolicyError("ctx_batch requires literal shell command strings or objects")
            extracted.append(cmd)
        return extracted
    raise PolicyError(f"Unsupported tool for shell safety check: {tool}")


def deny(reason):
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def _node_bytes(node, source):
    return source[node.start_byte : node.end_byte]


def _node_text(node, source):
    return _node_bytes(node, source).decode("utf-8", errors="surrogateescape")


def _heredoc_is_quoted(redirect_node, source):
    start_node = next((c for c in redirect_node.children if c.type == "heredoc_start"), None)
    if start_node is None:
        return False
    raw = _node_bytes(start_node, source)
    return any(b in raw for b in (b"'", b'"', b"\\"))


def _strip_line_continuations(source, root):
    """Remove unquoted/double-quoted POSIX `\\<LF>` continuations outside raw strings, comments, and quoted heredocs."""
    protected = []

    def collect(node):
        if node.type in {"raw_string", "ansi_c_string", "comment"}:
            protected.append((node.start_byte, node.end_byte))
            return
        if node.type == "heredoc_redirect" and _heredoc_is_quoted(node, source):
            body = next((c for c in node.children if c.type == "heredoc_body"), None)
            if body is not None:
                protected.append((body.start_byte, body.end_byte))
            return
        for child in node.children:
            collect(child)

    collect(root)
    protected.sort()
    out = bytearray()
    n = len(source)
    i = 0
    p_idx = 0
    changed = False
    while i < n:
        while p_idx < len(protected) and protected[p_idx][1] <= i:
            p_idx += 1
        if p_idx < len(protected) and protected[p_idx][0] <= i < protected[p_idx][1]:
            end = protected[p_idx][1]
            out.extend(source[i:end])
            i = end
            continue
        if source[i] == 92 and i + 1 < n and source[i + 1] == 10:  # `\\\n`
            # Count immediately preceding backslashes; an even count means this backslash starts a line continuation.
            bs = 0
            j = i - 1
            while j >= 0 and source[j] == 92:
                bs += 1
                j -= 1
            if bs % 2 == 0:
                changed = True
                i += 2
                continue
        out.append(source[i])
        i += 1
    return bytes(out) if changed else source


def _validate_heredoc(node, source):
    """Reject malformed heredoc delimiters that tree-sitter-bash accepts more permissively than POSIX shells."""
    op_node = node.children[0] if node.children else None
    start_node = next((c for c in node.children if c.type == "heredoc_start"), None)
    end_node = next((c for c in node.children if c.type == "heredoc_end"), None)
    if op_node is None or start_node is None or end_node is None or end_node.start_byte == end_node.end_byte:
        raise PolicyError("Unterminated or malformed heredoc")
    op_bytes = _node_bytes(op_node, source)
    gap = source[op_node.end_byte : start_node.start_byte]
    if any(b not in (32, 9) for b in gap):  # space or tab only before delimiter
        raise PolicyError("Unsupported control whitespace before heredoc delimiter")
    line_start = source.rfind(b"\n", 0, end_node.start_byte) + 1
    prefix = source[line_start : end_node.start_byte]
    if op_bytes == b"<<-" and any(b != 9 for b in prefix):
        raise PolicyError("Malformed <<- heredoc closing delimiter")
    if op_bytes != b"<<-" and prefix:
        raise PolicyError("Malformed << heredoc closing delimiter")
    if end_node.end_byte < len(source) and source[end_node.end_byte] != 10:
        raise PolicyError("Heredoc closing delimiter must end its line")


def _parse_bash(text):
    """Parse Bash source via tree-sitter-bash, normalizing line continuations and failing closed on syntax errors."""
    source = text.encode("utf-8", errors="surrogateescape")
    tree = _BASH_PARSER.parse(source)
    root = tree.root_node
    if not root.has_error and b"\\\n" in source:
        normalized = _strip_line_continuations(source, root)
        if normalized != source:
            source = normalized
            tree = _BASH_PARSER.parse(source)
            root = tree.root_node
    if root.has_error:
        raise PolicyError("Unsupported or malformed shell syntax")

    def validate_heredocs(node):
        if node.type == "heredoc_redirect":
            _validate_heredoc(node, source)
        for child in node.children:
            validate_heredocs(child)

    validate_heredocs(root)
    return source, root


def _decode_ansi_c_string(raw):
    """Decode POSIX/Bash `$'...'` ANSI-C escape sequences into literal characters."""
    body = raw[2:-1]
    out = []
    i = 0
    n = len(body)
    while i < n:
        ch = body[i]
        if ch != "\\" or i + 1 >= n:
            out.append(ch)
            i += 1
            continue
        nxt = body[i + 1]
        if nxt in ANSI_C_SIMPLE_ESCAPES:
            out.append(ANSI_C_SIMPLE_ESCAPES[nxt])
            i += 2
        elif nxt == "x":
            m = re.match(r"[0-9A-Fa-f]{1,2}", body[i + 2 :])
            if m:
                out.append(chr(int(m.group(0), 16)))
                i += 2 + len(m.group(0))
            else:
                out.append("\\x")
                i += 2
        elif nxt in {"u", "U"}:
            width = 4 if nxt == "u" else 8
            m = re.match(rf"[0-9A-Fa-f]{{1,{width}}}", body[i + 2 :])
            if m:
                code = int(m.group(0), 16)
                out.append(chr(code) if 0 <= code <= 0x10FFFF else "")
                i += 2 + len(m.group(0))
            else:
                out.append("\\" + nxt)
                i += 2
        elif "0" <= nxt <= "7":
            m = re.match(r"[0-7]{1,3}", body[i + 1 :])
            out.append(chr(int(m.group(0), 8) & 0xFF))
            i += 1 + len(m.group(0))
        elif nxt == "c" and i + 2 < n:
            out.append(chr(ord(body[i + 2].upper()) ^ 0x40))
            i += 3
        else:
            out.append("\\" + nxt)
            i += 2
    return "".join(out)


def _decode_unquoted_word(raw):
    """Decode backslash escapes in an unquoted word and detect unescaped glob metacharacters."""
    out = []
    has_glob = False
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch == "\\" and i + 1 < n:
            if raw[i + 1] == "\n":
                i += 2
                continue
            out.append(raw[i + 1])
            i += 2
            continue
        if ch in {"*", "?", "["}:
            has_glob = True
        out.append(ch)
        i += 1
    return "".join(out), has_glob


def _decode_double_quoted_content(raw):
    """Unescape POSIX double-quote escapes (`\\$`, `` \\` ``, `\\"`, `\\\\`, `\\<LF>`)."""
    out = []
    i = 0
    n = len(raw)
    while i < n:
        if raw[i] == "\\" and i + 1 < n:
            nxt = raw[i + 1]
            if nxt == "\n":
                i += 2
                continue
            if nxt in {'$', '`', '"', '\\'}:
                out.append(nxt)
                i += 2
                continue
        out.append(raw[i])
        i += 1
    return "".join(out)


def _has_unquoted_brace_expansion(parts):
    """Return True if unquoted segments contain `{...}` with a `,` or `..` brace separator (ignoring literal `{}`)."""
    depth = 0
    has_sep = False
    for is_unquoted, raw in parts:
        if not is_unquoted:
            continue
        i = 0
        n = len(raw)
        while i < n:
            ch = raw[i]
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "{":
                depth += 1
            elif ch == "}" and depth > 0:
                if has_sep:
                    return True
                depth -= 1
                if depth == 0:
                    has_sep = False
            elif depth > 0 and (ch == "," or raw[i : i + 2] == ".."):
                has_sep = True
            i += 1
    return False


def _decode_word_node(node, source):
    """Decode a tree-sitter-bash word/argument node into a structured `_Token`."""
    if node.type == "command_name":
        children = [c for c in node.children if c.is_named]
        if len(children) == 1:
            return _decode_word_node(children[0], source)
        return _decode_parts(children, source)
    if node.type == "concatenation":
        return _decode_parts(node.children, source)
    return _decode_parts([node], source)


def _decode_single_part(node, source, in_double=False):
    """Decode one atomic part into `(text, is_dyn, may_split, has_meta, key_dyn, unquoted_seg)`."""
    kind = node.type
    raw = _node_text(node, source)
    if kind == "raw_string":
        return raw[1:-1], False, False, False, False, (False, "")
    if kind == "ansi_c_string":
        return _decode_ansi_c_string(raw), False, False, False, False, (False, "")
    if kind == "number":
        return raw, False, False, False, False, (not in_double, raw)
    if kind == "word" or kind == "variable_name":
        if in_double:
            return _decode_double_quoted_content(raw), False, False, False, False, (False, "")
        text, has_glob = _decode_unquoted_word(raw)
        return text, False, has_glob, has_glob, False, (True, raw)
    if kind == "brace_expression":
        return raw, False, True, True, False, (False, "")
    if kind == "translated_string":
        inner = next((c for c in node.children if c.type == "string"), None)
        if inner is not None:
            return _decode_single_part(inner, source, in_double=False)
        return raw, False, False, False, False, (False, "")
    if kind == "string":
        chunks = []
        is_dyn = False
        may_split = False
        key_dyn = False
        saw_eq = False
        for child in node.children:
            if not child.is_named:
                continue
            if child.type == "string_content":
                decoded = _decode_double_quoted_content(_node_text(child, source))
                chunks.append(decoded)
                if "=" in decoded:
                    saw_eq = True
            elif child.type in DYNAMIC_NODE_TYPES:
                child_raw = _node_text(child, source)
                chunks.append(child_raw)
                is_dyn = True
                if not saw_eq:
                    key_dyn = True
                if child_raw == "$@" or DOUBLE_QUOTE_SPLIT_EXPANSION.fullmatch(child_raw):
                    may_split = True
            else:
                part_text, part_dyn, part_split, _, part_key_dyn, _ = _decode_single_part(child, source, in_double=True)
                if not saw_eq:
                    if part_key_dyn or (part_dyn and "=" not in part_text):
                        key_dyn = True
                    if "=" in part_text:
                        saw_eq = True
                chunks.append(part_text)
                is_dyn |= part_dyn
                may_split |= part_split
        return "".join(chunks), is_dyn, may_split, False, key_dyn, (False, "")
    if kind in DYNAMIC_NODE_TYPES:
        return raw, True, not in_double, False, True, (False, "")
    if kind == "variable_assignment":
        text, is_dyn, may_split, has_meta, key_dyn = _decode_assignment_as_word(node, source)
        return text, is_dyn, may_split, has_meta, key_dyn, (False, "")
    if kind == "concatenation":
        tok = _decode_parts(node.children, source)
        return tok.word, tok.is_dynamic, tok.may_split, tok.has_meta, tok.key_dynamic, (False, "")
    return raw, False, False, False, False, (not in_double, raw)


def _decode_assignment_as_word(node, source):
    """Decode a `variable_assignment` child (e.g. inside `export`/`declare`) as `(word, is_dyn, may_split, has_meta, key_dyn)`."""
    chunks = []
    is_dyn = False
    may_split = False
    has_meta = False
    key_dyn = False
    saw_eq = False
    for child in node.children:
        if not child.is_named:
            lit = _node_text(child, source)
            chunks.append(lit)
            if "=" in lit:
                saw_eq = True
            continue
        text, c_dyn, c_split, c_meta, c_key_dyn, _ = _decode_single_part(child, source)
        if not saw_eq and c_key_dyn:
            key_dyn = True
        chunks.append(text)
        is_dyn |= c_dyn
        may_split |= c_split
        has_meta |= c_meta
    return "".join(chunks), is_dyn, may_split, has_meta, key_dyn


def _decode_parts(nodes, source):
    """Combine adjacent AST parts of one shell word into a `_Token`."""
    chunks = []
    is_dyn = False
    may_split = False
    has_meta = False
    key_dynamic = False
    saw_eq = False
    unquoted_segments = []
    for child in nodes:
        if child.type == "comment":
            continue
        if not child.is_named:
            lit = _node_text(child, source)
            chunks.append(lit)
            unquoted_segments.append((True, lit))
            if "=" in lit:
                saw_eq = True
            continue
        if child.type == "variable_assignment":
            text, c_dyn, c_split, c_meta, c_key_dyn = _decode_assignment_as_word(child, source)
            if not saw_eq and c_key_dyn:
                key_dynamic = True
            saw_eq = True
            chunks.append(text)
            is_dyn |= c_dyn
            may_split |= c_split
            has_meta |= c_meta
            continue
        text, c_dyn, c_split, c_meta, c_key_dyn, seg = _decode_single_part(child, source)
        if not saw_eq:
            if c_key_dyn:
                key_dynamic = True
            if "=" in text:
                saw_eq = True
        chunks.append(text)
        is_dyn |= c_dyn
        may_split |= c_split
        has_meta |= c_meta
        unquoted_segments.append(seg)
    if _has_unquoted_brace_expansion(unquoted_segments):
        has_meta = True
        may_split = True
    return _Token("".join(chunks), is_dyn, may_split, has_meta, key_dynamic)


def is_single_literal_command(text, exe_name):
    """Return True if `text` is one bare literal command invoking `exe_name` without redirects or env assignments."""
    source, root = _parse_bash(text)
    stmts = [c for c in root.children if c.is_named and c.type != "comment"]
    if len(stmts) != 1 or stmts[0].type != "command":
        return False
    cmd = stmts[0]
    if any(c.type in {"variable_assignment", "file_redirect", "heredoc_redirect", "herestring_redirect"} for c in cmd.children):
        return False
    name_nodes = cmd.children_by_field_name("name")
    if len(name_nodes) != 1 or name_nodes[0].start_byte == name_nodes[0].end_byte:
        return False
    word_nodes = [name_nodes[0], *cmd.children_by_field_name("argument")]
    tokens = [_decode_word_node(w, source) for w in word_nodes]
    if any(t.is_dynamic or t.may_split or t.has_meta for t in tokens):
        return False
    return Path(tokens[0].word).name == exe_name


def _is_control_expansion(tok):
    return tok.is_dynamic or tok.has_meta


def _require_unsplit_value(tok, description):
    if tok.may_split or tok.has_meta:
        raise PolicyError(f"Quote or use a literal {description} value")


def _is_chdir_flag(wrapper, flag):
    chdir_flags = WRAPPER_CHDIR_FLAGS.get(wrapper, ())
    return (
        flag in chdir_flags
        or any(flag.startswith(opt + "=") for opt in chdir_flags if opt.startswith("--"))
        or any(len(opt) == 2 and flag.startswith("-") and not flag.startswith("--") and opt[1] in flag[1:] for opt in chdir_flags)
    )


def _is_wrapper_assignment(flag, after_double_dash=False):
    if "=" not in flag or flag.startswith("="):
        return False
    return after_double_dash or not flag.startswith("-")


def _record_wrapper_env_assignment(wrapper, token, env_names):
    if token.key_dynamic:
        raise PolicyError(f"Use literal environment names with {wrapper}")
    if token.may_split or token.has_meta:
        raise PolicyError(f"Quote dynamic {wrapper} environment value or use a literal")
    env_names.add(token.word.split("=", 1)[0])


def _extract_xargs_replace(flag, value_token=None):
    if flag == "-I":
        if _is_control_expansion(value_token):
            raise PolicyError("Use a literal xargs replace placeholder")
        return value_token.word
    if flag == "--replace":
        return "{}"
    if flag.startswith("--replace="):
        return flag.split("=", 1)[1]
    if flag.startswith("-I") and len(flag) > 2:
        return flag[2:]
    return None


def _consume_wrapper_flag(wrapper, flag, tokens, value_flags, opt_value_flags, bool_flags, env_names):
    if flag in value_flags:
        if not tokens:
            raise PolicyError(f"Missing {wrapper} {flag} value")
        val_tok = tokens.pop(0)
        _require_unsplit_value(val_tok, f"{wrapper} {flag}")
        if wrapper == "env" and flag in {"-u", "--unset"}:
            env_names.add(ENV_WILDCARD if val_tok.is_dynamic else val_tok.word)
        return _extract_xargs_replace(flag, val_tok) if wrapper == "xargs" else None
    if flag in opt_value_flags or any(opt.startswith("--") and flag.startswith(opt + "=") for opt in (*value_flags, *opt_value_flags)):
        if wrapper == "env" and flag.startswith("--unset="):
            env_names.add(flag.split("=", 1)[1])
        return _extract_xargs_replace(flag) if wrapper == "xargs" else None
    if flag in bool_flags:
        if wrapper == "env" and flag in {"-i", "--ignore-environment"}:
            env_names.add(ENV_WILDCARD)
        return None
    is_short_cluster = flag.startswith("-") and not flag.startswith("--") and len(flag) > 2
    if is_short_cluster and (flag[:2] in value_flags or all(f"-{ch}" in bool_flags for ch in flag[1:])):
        if wrapper == "env":
            if flag.startswith("-u"):
                env_names.add(flag[2:])
            elif "i" in flag[1:]:
                env_names.add(ENV_WILDCARD)
        return _extract_xargs_replace(flag) if wrapper == "xargs" else None
    raise PolicyError(f"Unsupported {wrapper} option: {flag}")


def _consume_wrapper_options(wrapper, tokens):
    value_flags = WRAPPER_VALUE_FLAGS.get(wrapper, set())
    opt_value_flags = WRAPPER_OPT_VALUE_FLAGS.get(wrapper, set())
    bool_flags = WRAPPER_BOOL_FLAGS.get(wrapper, set())
    accepts_env = wrapper in {"env", "sudo"}
    changed_dir = False
    xargs_replace = None
    env_names = set()
    while tokens and (tokens[0].word.startswith("-") or (accepts_env and _is_wrapper_assignment(tokens[0].word))):
        tok = tokens.pop(0)
        flag = tok.word
        if flag == "--":
            break
        if accepts_env and _is_wrapper_assignment(flag):
            _record_wrapper_env_assignment(wrapper, tok, env_names)
            continue
        if _is_control_expansion(tok):
            raise PolicyError(f"Use literal {wrapper} options")
        if wrapper == "env" and (
            flag.startswith("--split-string")
            or (flag.startswith("-") and not flag.startswith("--") and "S" in flag[1:])
        ):
            raise PolicyError("Use a literal command instead of env --split-string")
        if wrapper == "command" and re.fullmatch(r"-p?[vV]|-[vV]p", flag):
            # These options look the name up without running it.
            return [], changed_dir, True, xargs_replace, env_names
        if _is_chdir_flag(wrapper, flag):
            changed_dir = True
        found_replace = _consume_wrapper_flag(wrapper, flag, tokens, value_flags, opt_value_flags, bool_flags, env_names)
        if found_replace is not None:
            xargs_replace = found_replace
    if accepts_env:
        while tokens and _is_wrapper_assignment(tokens[0].word, after_double_dash=True):
            _record_wrapper_env_assignment(wrapper, tokens.pop(0), env_names)
    if wrapper == "timeout" and tokens:
        if _is_control_expansion(tokens[0]):
            raise PolicyError("Use a literal timeout duration")
        tokens.pop(0)
    return tokens, changed_dir, False, xargs_replace, env_names


_COMPOUND_HEAD_KEYWORDS = {"{", "if", "while", "until", "for", "case", "select", "(("}


def _unwrap_wrappers(tokens):
    tokens = list(tokens)
    saw_xargs = False
    xargs_replace = None
    changed_dir = False
    env_names = set()
    while tokens and not _is_control_expansion(tokens[0]):
        wrapper = Path(tokens[0].word).name
        if wrapper == "corepack":
            if saw_xargs:
                raise PolicyError("xargs cannot wrap corepack")
            if len(tokens) > 1:
                if _is_control_expansion(tokens[1]):
                    raise PolicyError("Use a literal corepack subcommand")
                if tokens[1].word.startswith("-") and tokens[1].word not in {"-v", "--version", "-h", "--help"}:
                    raise PolicyError(f"Unsupported corepack option: {tokens[1].word}")
                delegate_name = Path(tokens[1].word).name
                delegate_base = delegate_name.split("@", 1)[0] if not delegate_name.startswith("@") else delegate_name
                if delegate_base in COREPACK_DELEGATES:
                    tokens.pop(0)
                    if "@" in delegate_name:
                        tokens[0] = tokens[0]._replace(word=delegate_base)
                    continue
            break
        if wrapper not in WRAPPERS:
            break
        tokens.pop(0)
        if saw_xargs:
            raise PolicyError(f"xargs cannot wrap {wrapper}")
        if wrapper == "xargs":
            saw_xargs = True
        tokens, wrapper_chdir, lookup_only, replace_str, wrapper_env = _consume_wrapper_options(wrapper, tokens)
        changed_dir |= wrapper_chdir
        env_names |= wrapper_env
        if replace_str is not None:
            xargs_replace = replace_str
        if lookup_only:
            return [], changed_dir, env_names
        if wrapper in {"time", "coproc"}:
            # tree-sitter-bash parses `time`/`coproc` before `!`, inline env assignments, or compound keywords as flat arguments.
            while tokens and tokens[0].word == "!":
                tokens.pop(0)
            while tokens and SHELL_ASSIGNMENT.match(tokens[0].word):
                tok = tokens.pop(0)
                if tok.key_dynamic:
                    raise PolicyError(f"Use literal environment names with {wrapper}")
                if tok.has_meta:
                    raise PolicyError(f"Quote dynamic {wrapper} environment value or use a literal")
                env_names.add(tok.word.split("=", 1)[0].rstrip("+"))
            if tokens and (
                tokens[0].word in _COMPOUND_HEAD_KEYWORDS
                or (wrapper == "coproc" and len(tokens) >= 2 and tokens[1].word in _COMPOUND_HEAD_KEYWORDS)
            ):
                raise PolicyError(f"Use {wrapper} only with a single literal command, not a compound statement")
    if saw_xargs:
        if not tokens:
            raise PolicyError("xargs target command cannot be dynamic")
        if xargs_replace is not None and (not xargs_replace or xargs_replace in tokens[0].word):
            raise PolicyError("xargs placeholder cannot be used in the target command name")
        if Path(tokens[0].word).name in XARGS_BLOCKED_TARGETS:
            raise PolicyError("xargs cannot supply dynamic arguments to git, gh, find, HTTP clients, dev servers, or shells")
    return tokens, changed_dir, env_names


def _extract_fish_scripts(tokens):
    scripts = []
    index = 1
    while index < len(tokens):
        tok = tokens[index]
        token = tok.word
        if _is_control_expansion(tok):
            raise PolicyError("Use literal fish options before commands")
        if token == "--":
            break
        if token in {"-c", "-C", "--command", "--init-command"}:
            if index + 1 >= len(tokens):
                raise PolicyError(f"Missing fish {token} command string")
            if _is_control_expansion(tokens[index + 1]):
                raise PolicyError(f"Use a literal fish {token} command string")
            scripts.append(tokens[index + 1].word)
            index += 2
            continue
        if token.startswith(("--command=", "--init-command=")):
            scripts.append(token.split("=", 1)[1])
            index += 1
            continue
        if token in FISH_VALUE_OPTIONS:
            if index + 1 < len(tokens):
                _require_unsplit_value(tokens[index + 1], f"fish {token}")
            index += 2
            continue
        if token.startswith("--"):
            index += 1
            continue
        if token.startswith("-") and len(token) > 1:
            for pos, ch in enumerate(token[1:]):
                if ch in {"c", "C"}:
                    remainder = token[pos + 2 :]
                    if remainder:
                        scripts.append(remainder)
                    elif index + 1 < len(tokens):
                        if _is_control_expansion(tokens[index + 1]):
                            raise PolicyError(f"Use a literal fish -{ch} command string")
                        scripts.append(tokens[index + 1].word)
                        index += 1
                    else:
                        raise PolicyError(f"Missing fish -{ch} command string")
                    break
            index += 1
            continue
        break
    return scripts


def _enables_export_opt(text):
    norm = text.replace("_", "").replace("-", "").lower()
    return "allexport" in norm or "keyword" in norm


def _extract_posix_shell_scripts(tokens):
    exe = Path(tokens[0].word).name
    index = 1
    has_c = False
    exports_env = False
    while index < len(tokens):
        tok = tokens[index]
        token = tok.word
        if _is_control_expansion(tok):
            raise PolicyError(f"Use literal {exe} options before commands")
        if token in {"--", "-"}:
            index += 1
            break
        if token in SHELL_VALUE_OPTIONS:
            if index + 1 < len(tokens):
                _require_unsplit_value(tokens[index + 1], f"{exe} {token}")
                if token in {"-o", "+o"} and _enables_export_opt(tokens[index + 1].word):
                    exports_env = True
            index += 2
            continue
        if token.startswith("--"):
            if _enables_export_opt(token[2:]):
                exports_env = True
            index += 1
            continue
        if token.startswith(("-", "+")) and len(token) > 1:
            chars = token[1:]
            for pos, ch in enumerate(chars):
                if ch == "c" and token.startswith("-"):
                    has_c = True
                elif ch in {"a", "k"} and token.startswith("-"):
                    exports_env = True
                elif ch in {"o", "O"}:
                    if pos < len(chars) - 1:
                        raise PolicyError(f"Separate {token} options before shell commands")
                    if index + 1 < len(tokens):
                        _require_unsplit_value(tokens[index + 1], f"{exe} {token}")
                        if ch == "o" and _enables_export_opt(tokens[index + 1].word):
                            exports_env = True
                    index += 1
                    break
            index += 1
            continue
        break
    if not has_c:
        return [], exports_env
    if index >= len(tokens):
        raise PolicyError(f"Missing {exe} -c command string")
    if _is_control_expansion(tokens[index]):
        raise PolicyError(f"Use a literal {exe} -c command string")
    return [tokens[index].word], exports_env


def _is_npm_call_flag(tok):
    return tok in {"-c", "--call"} or tok.startswith("--call=") or (tok.startswith("-") and not tok.startswith("--") and "c" in tok[1:])


def _extract_npm_exec_scripts(tokens):
    """Extract shell strings passed to `npx -c`/`--call` or `npm exec`/`exe`/`x`."""
    exe = Path(tokens[0].word).name
    if exe not in {"npm", "npx"}:
        return []
    sep = next((j for j in range(1, len(tokens)) if tokens[j].word == "--"), len(tokens))
    head = tokens[1:sep]
    if exe == "npm" and not any(t.word in {"exec", "exe", "x"} for t in head):
        return []
    value_flags, bool_flags = pkg_exec_option_flags(exe)
    value_flags = value_flags - {"-c", "--call"}
    scripts = []
    i = 0
    while i < len(head):
        tok = head[i].word
        if exe == "npm" and tok in {"exec", "exe", "x"}:
            i += 1
            continue
        if not tok.startswith("-"):
            break
        if tok in {"-c", "--call"}:
            if i + 1 >= len(head):
                raise PolicyError(f"Missing {exe} {tok} command string")
            if head[i + 1].word.startswith("-") or _is_control_expansion(head[i + 1]):
                raise PolicyError(f"Use a single literal {exe} {tok} command string")
            scripts.append(head[i + 1].word)
            i += 2
            continue
        if tok.startswith("--call="):
            scripts.append(tok.split("=", 1)[1])
            i += 1
            continue
        if tok.startswith("-") and not tok.startswith("--") and "c" in tok[1:]:
            pos = tok.find("c", 1)
            remainder = tok[pos + 1 :]
            if remainder:
                scripts.append(remainder)
            elif i + 1 < len(head):
                if head[i + 1].word.startswith("-") or _is_control_expansion(head[i + 1]):
                    raise PolicyError(f"Use a single literal {exe} -c command string")
                scripts.append(head[i + 1].word)
                i += 1
            else:
                raise PolicyError(f"Missing {exe} -c command string")
            i += 1
            continue
        if tok in value_flags:
            if i + 1 < len(head):
                if head[i + 1].word.startswith("-"):
                    raise PolicyError(f"Missing {exe} {tok} value before {head[i + 1].word}")
                _require_unsplit_value(head[i + 1], f"{exe} {tok}")
            i += 2
            continue
        next_word = head[i + 1].word if i + 1 < len(head) else None
        _check_pkg_dangerous_flag(exe, tok, next_word)
        step, matched = step_pkg_option(exe, tok, next_word, set(), bool_flags)
        if matched:
            i += step
            continue
        for k in range(i + 1, len(head)):
            if _is_npm_call_flag(head[k].word):
                raise PolicyError(f"Use --flag=value before {exe} -c")
            if _is_control_expansion(head[k]) and (
                k <= i + 2 or head[k - 1].word.startswith("-") or head[k - 1].word in {"exec", "exe", "x"}
            ):
                raise PolicyError(f"Use --flag=value before dynamic {exe} options")
        break
    return scripts


def _extract_shell_c_scripts(tokens):
    exe = Path(tokens[0].word).name
    if exe == "fish":
        return _extract_fish_scripts(tokens), False
    if exe in POSIX_SHELLS:
        return _extract_posix_shell_scripts(tokens)
    return _extract_npm_exec_scripts(tokens), False


def _check_git_config_entry(value):
    key = value.split("=", 1)[0].strip().lower()
    if key in GIT_SAFE_CONFIG_KEYS or key.startswith(GIT_SAFE_CONFIG_PREFIXES):
        return
    raise PolicyError(f"Inline git config key {key} is not allowed")


def _skip_cli_options(tokens, start, value_opts, context, on_option=None):
    i = start
    while i < len(tokens):
        tok = tokens[i]
        word = tok.word
        if _is_control_expansion(tok):
            raise PolicyError(f"Use literal {context} options and subcommand")
        if word == "--":
            next_idx = i + 1
            if next_idx < len(tokens) and _is_control_expansion(tokens[next_idx]):
                raise PolicyError(f"Use literal {context} options and subcommand")
            return next_idx
        if word in value_opts:
            val_tok = tokens[i + 1] if i + 1 < len(tokens) else None
            if val_tok is not None:
                _require_unsplit_value(val_tok, f"{context} {word}")
            if on_option is not None:
                on_option(word, val_tok)
            i += 2
            continue
        if word.startswith("-"):
            if on_option is not None:
                on_option(word, None)
            i += 1
            continue
        return i
    return i


def _validate_git_tokens(tokens):
    def on_git_opt(opt, val_tok):
        if opt == "--exec-path" or opt.startswith("--exec-path="):
            raise PolicyError("Inline git --exec-path override is not allowed")
        if opt in {"-c", "--config-env"} and val_tok is not None:
            if val_tok.key_dynamic:
                raise PolicyError("Use literal git config keys with -c")
            _check_git_config_entry(val_tok.word)
        elif opt.startswith("-c") and len(opt) > 2:
            _check_git_config_entry(opt[2:])
        elif opt.startswith("--config-env="):
            _check_git_config_entry(opt.split("=", 1)[1])
        elif (
            opt not in GIT_GLOBAL_VALUE_OPTS
            and opt not in GIT_GLOBAL_BOOL_OPTS
            and "=" not in opt
            and not opt.startswith("-C")
        ):
            raise PolicyError(f"Unsupported git global option: {opt}")

    sub_idx = _skip_cli_options(tokens, 1, GIT_GLOBAL_VALUE_OPTS, "git", on_git_opt)
    if sub_idx < len(tokens):
        sub = tokens[sub_idx].word
        if sub in {"send-pack", "http-push"} or sub.startswith("remote-"):
            raise PolicyError(f"Use explicit git push/fetch instead of git {sub}")
        if sub == "subtree":
            _skip_cli_options(tokens, sub_idx + 1, GIT_SUBTREE_VALUE_OPTS, "git subtree")


def _validate_gh_tokens(tokens):
    sub_idx = _skip_cli_options(tokens, 1, GH_VALUE_OPTS, "gh")
    if sub_idx >= len(tokens):
        return
    sub = tokens[sub_idx].word
    if sub == "pr":
        action_idx = _skip_cli_options(tokens, sub_idx + 1, GH_VALUE_OPTS, "gh pr")
        if action_idx < len(tokens) and tokens[action_idx].word == "merge" and any(_is_control_expansion(t) for t in tokens[action_idx + 1 :]):
            raise PolicyError("Use literal arguments with gh pr merge")
    elif sub == "api":
        rest = tokens[sub_idx + 1 :]
        # Allow a single quoted dynamic GET endpoint (no flags or body).
        if any(_is_control_expansion(t) for t in rest) and not (len(rest) == 1 and not rest[0].may_split and not rest[0].has_meta):
            raise PolicyError("Use literal options and endpoints with gh api")


def _validate_pkg_leading_options(runner, context, tokens, start, value_flags=None, bool_flags=None):
    runner = canonical_pkg_runner(runner)
    if value_flags is None:
        value_flags = PKG_VALUE_FLAGS_BY_RUNNER.get(runner, set())
    if bool_flags is None:
        bool_flags = PKG_BOOL_FLAGS_BY_RUNNER.get(runner, set())
    i = start
    while i < len(tokens):
        tok = tokens[i]
        word = tok.word
        if _is_control_expansion(tok):
            raise PolicyError(f"Use literal {context} options and subcommand")
        if word == "--":
            next_idx = i + 1
            if next_idx < len(tokens) and _is_control_expansion(tokens[next_idx]):
                raise PolicyError(f"Use literal {context} options and subcommand")
            return next_idx
        next_word = tokens[i + 1].word if i + 1 < len(tokens) else None
        _check_pkg_dangerous_flag(runner, word, next_word)
        if word in value_flags and i + 1 < len(tokens):
            _require_unsplit_value(tokens[i + 1], f"{context} {word}")
        step, matched = step_pkg_option(runner, word, next_word, value_flags, bool_flags)
        if matched:
            i += step
            continue
        if word.startswith("-"):
            for idx, item in enumerate(tokens[i + 1 :]):
                if item.word in PKG_RUN_SUBCOMMANDS:
                    _validate_pkg_leading_options(runner, context, tokens, i + 1 + idx + 1)
                elif item.word in PKG_EXEC_SUBCOMMANDS:
                    ex_val, ex_bool = pkg_exec_option_flags(runner, item.word)
                    _validate_pkg_leading_options(runner, context, tokens, i + 1 + idx + 1, ex_val, ex_bool)
            j = i + 1
            if j < len(tokens) and _is_control_expansion(tokens[j]):
                raise PolicyError(f"Use --flag=value before dynamic {context} subcommands")
            if j < len(tokens) and not tokens[j].word.startswith("-"):
                j += 1
            _validate_pkg_leading_options(runner, context, tokens, j, value_flags, bool_flags)
            return len(tokens)
        return i
    return i


def _pnpm_trailing_scan_end(tokens, start_idx, sep):
    cands = [idx for idx in pkg_candidate_subcommands("pnpm", tokens, start_idx) if idx < sep]
    if not cands or any(tokens[idx].word in PNPM_BUILTIN_SUBCOMMANDS for idx in cands):
        return sep
    end = 0
    for idx in cands:
        word = tokens[idx].word
        if word in {"exec", "dlx"}:
            cand_end = idx
        elif word in {"recursive", "multi", "m"}:
            cand_end = _pnpm_trailing_scan_end(tokens, idx + 1, sep)
        elif word == "with" and idx + 1 < sep:
            cand_end = _pnpm_trailing_scan_end(tokens, idx + 2, sep)
        else:
            cand_end = sep
        end = max(end, cand_end)
    return end


def _validate_runner_tokens(exe, tokens):
    if exe in {"npm", "pnpm"}:
        sep = next((i for i in range(1, len(tokens)) if tokens[i].word == "--"), len(tokens))
        scan_end = _pnpm_trailing_scan_end(tokens, 1, sep) if exe == "pnpm" else sep
        for i in range(1, scan_end):
            next_word = tokens[i + 1].word if i + 1 < scan_end else None
            _check_pkg_dangerous_flag(exe, tokens[i].word, next_word)
    if exe in PKG_RUNNERS:
        sub_idx = _validate_pkg_leading_options(exe, exe, tokens, 1)
        if sub_idx < len(tokens) and tokens[sub_idx].word in PKG_RUN_SUBCOMMANDS:
            script_idx = _validate_pkg_leading_options(exe, f"{exe} {tokens[sub_idx].word}", tokens, sub_idx + 1)
            if script_idx < len(tokens) and _is_control_expansion(tokens[script_idx]):
                raise PolicyError(f"Use a literal {exe} run script name")
        elif sub_idx < len(tokens) and tokens[sub_idx].word in PKG_EXEC_SUBCOMMANDS:
            sub = tokens[sub_idx].word
            ex_val, ex_bool = pkg_exec_option_flags(exe, sub)
            _validate_pkg_leading_options(exe, f"{exe} {sub}", tokens, sub_idx + 1, ex_val, ex_bool)
    elif exe in NPX_RUNNERS:
        ex_val, ex_bool = pkg_exec_option_flags(exe)
        _validate_pkg_leading_options(exe, exe, tokens, 1, ex_val, ex_bool)
    elif exe in DIRECT_DEV_SERVERS:
        _skip_cli_options(tokens, 1, set(), exe)


def _validate_dynamic_control_tokens(tokens):
    exe = Path(tokens[0].word).name
    if exe == "git":
        _validate_git_tokens(tokens)
    elif exe == "gh":
        _validate_gh_tokens(tokens)
    elif exe in PKG_RUNNERS or exe in NPX_RUNNERS or exe in DIRECT_DEV_SERVERS:
        _validate_runner_tokens(exe, tokens)


def _scan_pkg_pre_flags(runner, tokens, end_idx, start=1):
    runner = canonical_pkg_runner(runner)
    value_flags = PKG_VALUE_FLAGS_BY_RUNNER.get(runner, set())
    bool_flags = PKG_BOOL_FLAGS_BY_RUNNER.get(runner, set())
    changed_dir = False
    shell_mode = False
    i = start
    while i < end_idx:
        word = tokens[i].word
        next_word = tokens[i + 1].word if i + 1 < end_idx else None
        if _is_pkg_chdir_flag(runner, word):
            changed_dir = True
        if runner == "pnpm" and _is_pnpm_shell_mode_flag(word):
            shell_mode = True
        step, matched = step_pkg_option(runner, word, next_word, value_flags, bool_flags)
        i += step if matched else 1
    return changed_dir, shell_mode


def _expand_pkg_exec_tail(runner, sub, tokens, start_idx, depth, initial_shell_mode=False):
    runner = canonical_pkg_runner(runner)
    context = runner if runner == sub else f"{runner} {sub}"
    changed_dir = False
    if runner == "bun" and sub == "exec":
        value_flags = BUN_EXEC_VALUE_FLAGS
        bool_flags = PKG_BOOL_FLAGS_BY_RUNNER["bun"]
        i = start_idx
        while i < len(tokens) and tokens[i].word.startswith("-"):
            tok = tokens[i]
            word = tok.word
            if _is_control_expansion(tok):
                raise PolicyError("Use literal bun exec options and command string")
            if word == "--":
                i += 1
                break
            next_word = tokens[i + 1].word if i + 1 < len(tokens) else None
            _check_pkg_dangerous_flag("bun", word, next_word)
            if _is_pkg_chdir_flag("bun", word):
                changed_dir = True
            if word in value_flags and i + 1 < len(tokens):
                _require_unsplit_value(tokens[i + 1], f"bun exec {word}")
            step, matched = step_pkg_option("bun", word, next_word, value_flags, bool_flags)
            if matched:
                i += step
                continue
            raise PolicyError(f"Unsupported bun exec option: {word}; use --flag=value or --")
        if i >= len(tokens):
            return [], changed_dir
        if _is_control_expansion(tokens[i]):
            raise PolicyError("Use a literal bun exec command string")
        return commands(tokens[i].word, depth + 1), changed_dir

    value_flags, bool_flags = pkg_exec_option_flags(runner, sub)
    shell_mode = initial_shell_mode
    i = start_idx
    while i < len(tokens):
        tok = tokens[i]
        word = tok.word
        if _is_control_expansion(tok):
            raise PolicyError(f"Use literal {context} options and command")
        if word == "--":
            i += 1
            break
        if not word.startswith("-"):
            break
        next_word = tokens[i + 1].word if i + 1 < len(tokens) else None
        _check_pkg_dangerous_flag(runner, word, next_word)
        if _is_pkg_chdir_flag(runner, word):
            changed_dir = True
        if runner in {"pnpm", "pnpx"} and _is_pnpm_shell_mode_flag(word):
            shell_mode = True
            i += 1
            continue
        if runner in {"npm", "npx"} and word.startswith("-") and not word.startswith("--") and len(word) > 2 and "c" in word[1:]:
            pos = word.find("c", 1)
            i += 2 if pos == len(word) - 1 else 1
            continue
        if word in value_flags and i + 1 < len(tokens):
            _require_unsplit_value(tokens[i + 1], f"{context} {word}")
        step, matched = step_pkg_option(runner, word, next_word, value_flags, bool_flags)
        if matched:
            i += step
            continue
        raise PolicyError(f"Unsupported {context} option: {word}; use --flag=value or --")

    rest = tokens[i:]
    if not rest:
        return [], changed_dir
    if shell_mode:
        if any(_is_control_expansion(t) for t in rest):
            raise PolicyError(f"Use a literal {context} shell command string")
        script = rest[0].word if len(rest) == 1 else " ".join(t.word for t in rest)
        return commands(script, depth + 1), changed_dir
    return _expand_parsed_command(rest, depth + 1), changed_dir


_PNPM_ALWAYS_EXPAND_NAMES = {
    "exec", "dlx", "recursive", "multi", "m", "with", "rm", "git", "gh", "find", "corepack",
    "curl", "wget", *POSIX_SHELLS, "fish", *WRAPPERS, *PKG_RUNNERS, *NPX_RUNNERS,
}


def _expand_pnpm_after(tokens, start_idx, context, depth, pre_chdir, pre_shell):
    _validate_pkg_leading_options("pnpm", context, tokens, start_idx)
    expanded = []
    changed_dir = pre_chdir
    cands = pkg_candidate_subcommands("pnpm", tokens, start_idx)
    first_is_builtin = bool(cands) and tokens[cands[0]].word in PNPM_BUILTIN_SUBCOMMANDS
    for pos, cand_idx in enumerate(cands):
        sub_word = tokens[cand_idx].word
        if pos > 0 and first_is_builtin and sub_word not in _PNPM_ALWAYS_EXPAND_NAMES and Path(sub_word).name not in _PNPM_ALWAYS_EXPAND_NAMES:
            continue
        inner_chdir, inner_shell = _scan_pkg_pre_flags("pnpm", tokens, cand_idx, start=start_idx)
        entries, tail_chdir = _expand_pnpm_subcommand(
            tokens, cand_idx, depth, pre_chdir or inner_chdir, pre_shell or inner_shell
        )
        expanded.extend(entries)
        changed_dir |= tail_chdir
    return expanded, changed_dir


def _expand_pnpm_subcommand(tokens, sub_idx, depth, pre_chdir, pre_shell):
    if sub_idx >= len(tokens):
        return [], pre_chdir
    sub = tokens[sub_idx].word
    if sub in {"exec", "dlx"}:
        entries, tail_chdir = _expand_pkg_exec_tail("pnpm", sub, tokens, sub_idx + 1, depth, pre_shell)
        return entries, pre_chdir or tail_chdir
    if sub in {"recursive", "multi", "m"}:
        return _expand_pnpm_after(tokens, sub_idx + 1, f"pnpm {sub}", depth, pre_chdir, pre_shell)
    if sub == "with":
        ver_idx = sub_idx + 1
        if ver_idx >= len(tokens):
            return [], pre_chdir
        if _is_control_expansion(tokens[ver_idx]):
            raise PolicyError("Use a literal pnpm with version")
        return _expand_pnpm_after(tokens, ver_idx + 1, "pnpm with", depth, pre_chdir, pre_shell)
    if sub not in PNPM_BUILTIN_SUBCOMMANDS:
        return _expand_parsed_command(tokens[sub_idx:], depth + 1), pre_chdir
    return [], pre_chdir


def _expand_pkg_exec_nested(exe, tokens, depth):
    if exe in NPX_RUNNERS:
        return _expand_pkg_exec_tail(exe, exe, tokens, 1, depth)
    if exe not in PKG_RUNNERS:
        return [], False
    runner = canonical_pkg_runner(exe)
    if runner == "pnpm":
        return _expand_pnpm_after(tokens, 1, exe, depth, False, False)
    allowed_subs = {"exec", "exe", "x"} if runner == "npm" else {"exec", "x", "run"} if runner == "bun" else {"exec", "dlx"}
    sub_idx = _validate_pkg_leading_options(runner, exe, tokens, 1)
    if sub_idx < len(tokens):
        pre_chdir, pre_shell = _scan_pkg_pre_flags(runner, tokens, sub_idx)
        sub = tokens[sub_idx].word
        if sub not in allowed_subs:
            return [], False
        entries, tail_chdir = _expand_pkg_exec_tail(runner, sub, tokens, sub_idx + 1, depth, pre_shell)
        return entries, pre_chdir or tail_chdir
    expanded = []
    changed_dir = False
    for idx in range(1, len(tokens)):
        if tokens[idx].word in allowed_subs:
            pre_chdir, pre_shell = _scan_pkg_pre_flags(runner, tokens, idx)
            entries, tail_chdir = _expand_pkg_exec_tail(runner, tokens[idx].word, tokens, idx + 1, depth, pre_shell)
            expanded.extend(entries)
            changed_dir |= pre_chdir or tail_chdir
    return expanded, changed_dir


def _expand_nested_commands(tokens, depth):
    exe = Path(tokens[0].word).name
    nested_commands = []
    scripts, exports_env = _extract_shell_c_scripts(tokens)
    for script in scripts:
        nested_commands.extend(commands(script, depth + 1))
    pkg_nested, nested_changed_dir = _expand_pkg_exec_nested(exe, tokens, depth)
    nested_commands.extend(pkg_nested)
    if exe == "find":
        i = 1
        while i < len(tokens):
            tok = tokens[i]
            word = tok.word
            if word in {"-exec", "-execdir", "-ok", "-okdir"}:
                if word in {"-execdir", "-okdir"}:
                    nested_changed_dir = True
                end = next((j for j in range(i + 1, len(tokens)) if tokens[j].word in {";", "+"}), len(tokens))
                if end == len(tokens):
                    raise PolicyError("Missing find -exec terminator")
                slice_tokens = tokens[i + 1 : end]
                if any(t.word in {"-exec", "-execdir", "-ok", "-okdir"} for t in slice_tokens):
                    raise PolicyError("Use explicit terminators for find -exec")
                if any(t.may_split or t.has_meta for t in slice_tokens):
                    raise PolicyError("Use literal or quoted arguments inside find -exec")
                nested_commands.extend(_expand_parsed_command(slice_tokens, depth + 1))
                i = end + 1
                continue
            if word in FIND_VALUE_PREDICATES:
                if i + 1 < len(tokens):
                    _require_unsplit_value(tokens[i + 1], f"find {word}")
                i += 2
                continue
            if _is_control_expansion(tok):
                raise PolicyError("Use literal find predicates and paths")
            i += 1
    return nested_commands, exports_env, nested_changed_dir


def _is_pkg_dangerous_env(name):
    if name in PKG_DANGEROUS_ENV_EXACT:
        return True
    norm = name.lower().replace("-", "_")
    for prefix in ("npm_config_", "pnpm_config_"):
        if norm.startswith(prefix) and _norm_pkg_opt_key(norm[len(prefix) :]) in PKG_DANGEROUS_CONFIG_SUFFIXES:
            return True
    return False


def _check_env_overrides(entries, env_names):
    """Reject inline, wrapper, or exported Git/GitHub/shell/package-runner environment overrides."""
    if not env_names:
        return
    if any(name in SHELL_ALWAYS_DANGEROUS_ENV or name.startswith("BASH_FUNC_") for name in env_names):
        raise PolicyError("Run commands without inline shell-control or exported-function environment overrides")
    has_exec_wildcard = ENV_EXEC_WILDCARD in env_names
    has_wildcard = has_exec_wildcard or ENV_WILDCARD in env_names
    has_git_exec_env = has_exec_wildcard or any(
        name.startswith(("GIT_CONFIG", "GIT_SSH")) or name in GIT_DANGEROUS_ENV_EXACT
        for name in env_names
    )
    has_gh_exec_env = has_exec_wildcard or bool(env_names & GH_EXEC_ENV)
    has_shell_exec_env = has_exec_wildcard or bool(env_names & SHELL_TARGET_DANGEROUS_ENV)
    has_npm_exec_env = has_exec_wildcard or any(_is_pkg_dangerous_env(name) for name in env_names)
    has_git_env = has_wildcard or any(name.startswith("GIT_") for name in env_names)
    has_gh_env = has_wildcard or bool(env_names & {"GH_REPO", "GH_HOST"})
    for entry in entries:
        exe = Path(entry[0]).name
        if has_git_exec_env and exe == "git":
            raise PolicyError("Run git without inline config or command-executing environment overrides")
        if has_gh_exec_env and exe == "gh":
            raise PolicyError("Run gh without inline config-directory or home environment overrides")
        if has_shell_exec_env and (exe in POSIX_SHELLS or exe == "fish"):
            raise PolicyError("Run shells without inline shell-control environment overrides")
        if has_npm_exec_env and exe in PKG_RUNNERS | NPX_RUNNERS:
            raise PolicyError("Run package runners without inline config-call or shell environment overrides")
        if has_git_env and exe == "git" and ("push" in entry[1:] or "subtree" in entry[1:]):
            raise PolicyError("Run git push without inline Git environment overrides")
        if has_gh_env and exe == "gh" and ("merge" in entry[1:] or "api" in entry[1:]):
            raise PolicyError("Run gh merge or api commands without inline GitHub environment overrides")


def _expand_parsed_command(tokens, depth, inline_env=()):
    if depth > 8:
        raise PolicyError("Shell nesting exceeds the supported limit")
    tokens, changed_dir, wrapper_env = _unwrap_wrappers(tokens)
    env_names = set(inline_env) | wrapper_env
    if not tokens:
        if any(name in SHELL_ALWAYS_DANGEROUS_ENV or name.startswith("BASH_FUNC_") for name in env_names):
            raise PolicyError("Run commands without inline shell-control or exported-function environment overrides")
        return []
    exe = Path(tokens[0].word).name
    if _is_control_expansion(tokens[0]) or exe in BLOCKED_SHELL_BUILTINS:
        raise PolicyError("Dynamic shell execution cannot be checked; use a literal command")
    _validate_dynamic_control_tokens(tokens)
    nested_commands, exports_env, nested_changed_dir = _expand_nested_commands(tokens, depth)
    changed_dir |= nested_changed_dir
    if exports_env:
        env_names.add(ENV_EXEC_WILDCARD)
    entries = [*nested_commands, [t.word for t in tokens]]
    _check_env_overrides(entries, env_names)
    if changed_dir and any(
        (Path(entry[0]).name == "git" and ("push" in entry[1:] or "subtree" in entry[1:]))
        or (Path(entry[0]).name == "gh" and ("merge" in entry[1:] or "api" in entry[1:]))
        for entry in entries
    ):
        raise PolicyError("Run git push or gh merge without wrapper directory changes (env -C, sudo -D, runner --dir/--cwd/--prefix, or find -execdir)")
    return entries


def _unescape_backtick_body(body, in_double=False):
    """Apply one POSIX backtick unescaping pass (`\\$`, `` \\` ``, `\\\\`, and `\\"` when double-quoted)."""
    out = []
    i = 0
    n = len(body)
    escapable = {"$", "`", "\\", '"'} if in_double else {"$", "`", "\\"}
    while i < n:
        if body[i] == "\\" and i + 1 < n and body[i + 1] in escapable:
            out.append(body[i + 1])
            i += 2
            continue
        out.append(body[i])
        i += 1
    return "".join(out)


def _extract_raw_substitutions(chunk_bytes, in_double=False, respect_single=False, extract_dollar=True):
    """Extract backtick and `$(...)` command substitutions from raw byte spans tree-sitter-bash leaves opaque."""
    scripts = []
    i = 0
    n = len(chunk_bytes)
    in_nested_double = False
    while i < n:
        b = chunk_bytes[i]
        if b == 92 and i + 1 < n:  # backslash escape
            i += 2
            continue
        if respect_single and b == 34:  # double quote inside pattern text
            in_nested_double = not in_nested_double
            i += 1
            continue
        if respect_single and not in_nested_double and b == 39:  # single quote
            close_q = chunk_bytes.find(b"'", i + 1)
            i = (close_q + 1) if close_q != -1 else (i + 1)
            continue
        if b == 96:  # backtick
            j = i + 1
            while j < n:
                if chunk_bytes[j] == 92 and j + 1 < n:
                    j += 2
                    continue
                if chunk_bytes[j] == 96:
                    body = chunk_bytes[i + 1 : j].decode("utf-8", errors="surrogateescape")
                    scripts.append(_unescape_backtick_body(body, in_double=in_double or in_nested_double))
                    i = j + 1
                    break
                j += 1
            else:
                raise PolicyError("Unterminated backtick substitution")
            continue
        if extract_dollar and chunk_bytes[i : i + 2] == b"$(":
            probe = b": " + chunk_bytes[i:]
            tree = _BASH_PARSER.parse(probe)
            matched = None
            stack = [tree.root_node]
            while stack:
                nd = stack.pop()
                if nd.start_byte == 2 and nd.type in {"command_substitution", "arithmetic_expansion"}:
                    matched = nd
                    break
                stack.extend(reversed(nd.children))
            if matched is not None and matched.type == "arithmetic_expansion" and not matched.has_error:
                i += 3
                continue
            if matched is None or matched.type != "command_substitution" or matched.has_error or probe[matched.end_byte - 1 : matched.end_byte] != b")":
                raise PolicyError("Unterminated or malformed command substitution")
            scripts.append(probe[4 : matched.end_byte - 1].decode("utf-8", errors="surrogateescape"))
            i += matched.end_byte - 2
            continue
        i += 1
    return scripts


def _is_inside_double_quotes(node):
    cur = node.parent
    while cur is not None:
        if cur.type == "string":
            return True
        if cur.type in {"command", "program", "command_substitution"}:
            return False
        cur = cur.parent
    return False


def _trailing_redirect_args(cmd_node):
    """Collect trailing command arguments that tree-sitter-bash attaches to sibling redirect nodes."""
    parent = cmd_node.parent
    if parent is None or parent.type != "redirected_statement":
        return []
    if parent.child_by_field_name("body") != cmd_node:
        return []
    extra = []
    for child in parent.children:
        if child.type == "file_redirect":
            dests = child.children_by_field_name("destination")
            extra.extend(dests[1:])
        elif child.type == "heredoc_redirect":
            extra.extend(child.children_by_field_name("argument"))
            for sub in child.children:
                if sub.type == "file_redirect":
                    extra.extend(sub.children_by_field_name("destination")[1:])
    extra.sort(key=lambda node: node.start_byte)
    return extra


def _group_adjacent_nodes(nodes):
    """Group children without separating whitespace into single word units (e.g. `declare -x G'IT_DIR'=/x`)."""
    groups = []
    for child in nodes:
        if child.type == "comment":
            continue
        if groups and groups[-1][-1].end_byte == child.start_byte:
            groups[-1].append(child)
        else:
            groups.append([child])
    return groups


def _collect_script_env(tokens, standalone_env, script_env):
    """Record environment variable names exported or unset by shell builtins in the script."""
    unwrapped, _, _ = _unwrap_wrappers(tokens)
    if not unwrapped:
        return
    exe = Path(unwrapped[0].word).name
    if exe in {"set", "setopt", "unsetopt", "shopt", "emulate"}:
        words = [t.word for t in unwrapped[1:]]
        if (
            (exe == "set" and any(
                (w.startswith("-") and not w.startswith("--") and ("a" in w[1:] or "k" in w[1:]))
                or _enables_export_opt(w)
                for w in words
            ))
            or (exe == "shopt" and any(_enables_export_opt(w) for w in words))
            or (exe in {"setopt", "unsetopt", "emulate"} and any(_enables_export_opt(w) for w in words))
        ):
            script_env.update(standalone_env)
            script_env.add(ENV_EXEC_WILDCARD)
        return
    if exe in {"export", "declare", "typeset", "local", "readonly"}:
        is_export = exe == "export" or any(
            t.word.startswith("-") and not t.word.startswith("--") and "x" in t.word[1:]
            for t in unwrapped[1:]
        )
        if not is_export:
            return
        for tok in unwrapped[1:]:
            if tok.word.startswith("-"):
                if _is_control_expansion(tok):
                    script_env.add(ENV_EXEC_WILDCARD)
                continue
            if SHELL_ASSIGNMENT.match(tok.word):
                if tok.key_dynamic:
                    script_env.add(ENV_EXEC_WILDCARD)
                else:
                    script_env.add(tok.word.split("=", 1)[0].rstrip("+"))
            elif _is_control_expansion(tok):
                script_env.add(ENV_EXEC_WILDCARD)
            else:
                script_env.add(tok.word)
        return
    if exe == "unset":
        for tok in unwrapped[1:]:
            if tok.word.startswith("-"):
                continue
            if _is_control_expansion(tok):
                script_env.add(ENV_WILDCARD)
            else:
                script_env.add(tok.word.split("[", 1)[0])


def commands(text, depth=0):
    if depth > 8:
        raise PolicyError("Shell nesting exceeds the supported limit")
    source, root = _parse_bash(text)
    raw = []
    standalone_env = set()
    nested_scripts = []

    def visit(node):
        kind = node.type
        if kind == "command_substitution" and source[node.start_byte : node.start_byte + 1] == b"`":
            body = _node_text(node, source)[1:-1]
            if "\\" in body:
                in_double = node.parent is not None and node.parent.type == "string"
                unescaped = _unescape_backtick_body(body, in_double=in_double)
                if unescaped != body:
                    nested_scripts.append(unescaped)
        elif kind == "heredoc_redirect" and not _heredoc_is_quoted(node, source):
            body_node = next((c for c in node.children if c.type == "heredoc_body"), None)
            if body_node is not None:
                content_nodes = [c for c in body_node.children if c.type == "heredoc_content"]
                chunks = [_node_bytes(c, source) for c in content_nodes] if content_nodes else [_node_bytes(body_node, source)]
                for chunk in chunks:
                    if b"`" in chunk:
                        nested_scripts.extend(_extract_raw_substitutions(chunk, in_double=False, respect_single=False, extract_dollar=False))
        elif kind == "expansion":
            in_double = _is_inside_double_quotes(node)
            stack = list(reversed(node.children))
            while stack:
                child = stack.pop()
                c_kind = child.type
                if c_kind in {"expansion", "command_substitution", "process_substitution", "heredoc_redirect", "string"}:
                    continue
                if c_kind in {"word", "regex"}:
                    chunk = _node_bytes(child, source)
                    if b"`" in chunk or b"$(" in chunk:
                        nested_scripts.extend(_extract_raw_substitutions(chunk, in_double=in_double, respect_single=True, extract_dollar=True))
                elif in_double and c_kind == "raw_string":
                    # Inside `"${...}"`, single quotes are literal characters and do not suppress `$()` or `` ` ``.
                    inner = _node_bytes(child, source)[1:-1]
                    if b"$(" in inner or b"`" in inner:
                        nested_scripts.extend(_extract_raw_substitutions(inner, in_double=True, respect_single=False, extract_dollar=True))
                elif child.children:
                    stack.extend(reversed(child.children))
        elif kind == "command":
            inline_env = set()
            for child in node.children:
                if child.type == "variable_assignment":
                    name_node = child.child_by_field_name("name")
                    if name_node is not None:
                        inline_env.add(_node_text(name_node, source).split("[", 1)[0])
            name_nodes = node.children_by_field_name("name")
            if name_nodes and name_nodes[0].start_byte < name_nodes[0].end_byte:
                word_nodes = [name_nodes[0], *node.children_by_field_name("argument"), *_trailing_redirect_args(node)]
                tokens = [_decode_word_node(w, source) for w in word_nodes]
                if tokens:
                    raw.append((tokens, inline_env))
            elif inline_env:
                standalone_env.update(inline_env)
        elif kind in {"declaration_command", "unset_command"}:
            groups = _group_adjacent_nodes(node.children)
            tokens = [_decode_parts(group, source) for group in groups]
            if tokens:
                raw.append((tokens, set()))
        elif kind == "variable_assignment":
            parent_kind = node.parent.type if node.parent is not None else None
            if parent_kind not in {"command", "declaration_command"}:
                name_node = node.child_by_field_name("name")
                if name_node is not None:
                    standalone_env.add(_node_text(name_node, source).split("[", 1)[0])
        for child in node.children:
            visit(child)

    visit(root)

    script_env = set()
    for tokens, _ in raw:
        _collect_script_env(tokens, standalone_env, script_env)

    expanded = []
    for script in nested_scripts:
        expanded.extend(commands(script, depth + 1))
    for tokens, inline_env in raw:
        expanded.extend(_expand_parsed_command(tokens, depth, inline_env))
    _check_env_overrides(expanded, script_env)
    return expanded


def run(check):
    payload = json.load(sys.stdin)
    try:
        result = check(payload)
    except (PolicyError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        if payload.get("hook_event_name") == "UserPromptSubmit":
            print(f"Merge authorization was not recorded: {error}", file=sys.stderr)
            sys.exit(2)
        result = deny(f"Hook 无法安全判断此次操作：{error}。请使用明确命令，并继续其他不受阻塞的任务。")
    print(json.dumps(result, ensure_ascii=False))
