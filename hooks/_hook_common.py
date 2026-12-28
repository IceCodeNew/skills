"""Shared shell parsing and Claude hook protocol."""

import json
import re
import subprocess
import sys
from pathlib import Path

import bashlex

WRAPPER_VALUE_FLAGS = {
    "sudo": {"-u", "-g", "-h", "-p", "-D", "-C", "-T", "--user", "--group", "--host", "--prompt", "--chdir", "--close-from", "--command-timeout"},
    "env": {"-u", "-C", "--unset", "--chdir"},
    "xargs": {"-n", "-P", "-I", "-L", "-E", "-d", "-s", "-a", "--max-args", "--max-procs", "--delimiter", "--arg-file"},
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
    # Omit sudo -s/-i/--login because shell-mode sudo re-parses arguments through $SHELL -c (and -i chdirs).
    "sudo": {"-n", "-E", "-H", "-P", "-S", "-A", "-b", "-k", "-K", "-l", "-v", "--non-interactive", "--preserve-env", "--set-home"},
    "env": {"-i", "-0", "--ignore-environment", "--null"},
    "command": {"-p", "-v", "-V"},
    "xargs": {"-0", "-r", "-t", "-p", "-x", "--null", "--no-run-if-empty", "--verbose", "--interactive"},
    "timeout": {"-v", "--foreground", "--preserve-status", "--verbose"},
    "exec": {"-c", "-l"},
    "time": {"-p", "-v", "--portability", "--verbose"},
}
WRAPPER_CHDIR_FLAGS = {
    "env": {"-C", "--chdir"},
    "sudo": {"-D", "--chdir"},
}
WRAPPERS = {*WRAPPER_VALUE_FLAGS, "command", "builtin", "nohup", "setsid", "busybox", "toybox", "noglob", "nocorrect", "-", "repeat"}
COREPACK_DELEGATES = {"npm", "npx", "pnpm", "pnpx", "yarn", "yarnpkg"}
SHELL_LANGUAGES = {"shell", "sh", "bash", "zsh", "dash", "ksh", "fish"}
SAFE_SCRIPT_LANGUAGES = {"python", "javascript", "typescript"}
POSIX_SHELLS = {"bash", "sh", "dash", "zsh", "ksh"}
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
PKG_RUN_SUBCOMMANDS = {"run", "run-", "run-s", "run-sc", "run-scr", "run-scri", "run-scrip", "run-script", "rum", "ur", "urn"}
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
# Verified flags that unconditionally consume a separate positional token in `bun exec`
# (excludes `--shell`, `--elide-lines`, `--filter`, `-F`, which do not consume `<script>` in `bun exec`).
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
    # Only bun flags that unconditionally consume a separate positional token belong here;
    # optional/ignored flags (-c/--config/--registry/--ca/--cafile/--minimum-release-age/--inspect*) require `=value`.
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
    """Return ordered unique candidate subcommand indices after package-runner flags from `start_idx`.

    Branches over both 0-arg and 1-arg interpretations of any unknown leading flag while memoizing
    visited indices so runtime stays linear in token count.
    """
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
HEREDOC_START = re.compile(r"<<(-?)[ \t]*([^ \t\n;&|()<>]+)")
SIMPLE_HEREDOC_DELIM = re.compile(r"""^(?:[A-Za-z_][A-Za-z0-9_-]*|'[A-Za-z_][A-Za-z0-9_-]*'|"[A-Za-z_][A-Za-z0-9_-]*")$""")
# Keep << and <<- separate so tabs cannot prematurely close a non-dash << heredoc,
# and restrict whitespace to space/tab so control characters like `\r` cannot smuggle delimiters in zsh.
HEREDOC_MESSAGE = re.compile(
    r"\$\([ \t]*cat[ \t]+<<[ \t]*(['\"])([A-Za-z_][A-Za-z0-9_-]*)\1[ \t]*\n((?:(?!\2(?:\n|[ \t]*\))).*\n)*)\2\n[ \t]*\)"
)
HEREDOC_TAB_MESSAGE = re.compile(
    r"\$\([ \t]*cat[ \t]+<<-[ \t]*(['\"])([A-Za-z_][A-Za-z0-9_-]*)\1[ \t]*\n((?:(?!\t*\2(?:\n|[ \t]*\))).*\n)*)\t*\2\n[ \t]*\)"
)


class PolicyError(Exception):
    """The operation cannot be checked safely."""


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
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}


def _parse_heredoc_delimiter(raw_word):
    """Accept only simple unescaped heredoc delimiters so shlex never diverges from bash/sh/zsh."""
    if not SIMPLE_HEREDOC_DELIM.fullmatch(raw_word):
        raise PolicyError(f"Unsupported heredoc delimiter: {raw_word}")
    return raw_word[1:-1] if raw_word[0] in {"'", '"'} else raw_word


def _skip_outer_heredocs(text, index, pending_heredocs):
    """Copy queued outer heredoc bodies verbatim without mutating quote state."""
    chunks = []
    length = len(text)
    for delimiter, strip_tabs in pending_heredocs:
        while index < length:
            nl = text.find("\n", index)
            line_end = length if nl == -1 else nl + 1
            line = text[index:line_end]
            chunks.append(line)
            index = line_end
            stripped = line.rstrip("\n")
            if strip_tabs:
                stripped = stripped.lstrip("\t")
            if stripped == delimiter:
                break
    return "".join(chunks), index


def _heredoc_body_has_safe_parens(body):
    """Ensure no unbalanced `)` can close `$(...)` early in bash 3.2 / sh."""
    if ")" not in body:
        return True
    # Fail closed on constructs that desync bash 3.2/sh comsub scanning when `)` is present.
    if any(marker in body for marker in ("\\\n", "$'", '$"', "${", "$(")):
        return False
    depth = 0
    in_single = False
    in_double = False
    in_backtick = False
    at_word_start = True
    i = 0
    n = len(body)
    while i < n:
        ch = body[i]
        if in_single:
            if ch == "'":
                in_single = False
            i += 1
            at_word_start = False
            continue
        if in_backtick:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "`":
                in_backtick = False
            i += 1
            at_word_start = False
            continue
        if ch == "\\" and i + 1 < n:
            i += 2
            at_word_start = False
            continue
        if not in_double and ch == "#" and at_word_start:
            nl = body.find("\n", i)
            i = n if nl == -1 else nl + 1
            at_word_start = True
            continue
        if not in_double and ch == "'":
            in_single = True
            i += 1
            at_word_start = False
            continue
        if ch == "`":
            in_backtick = True
            i += 1
            at_word_start = False
            continue
        if ch == '"':
            in_double = not in_double
            i += 1
            at_word_start = False
            continue
        if not in_double:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth < 0:
                    return False
            at_word_start = ch in " \t\n;|&()<>"
        else:
            at_word_start = False
        i += 1
    return True


def _replace_command_sub_heredocs(text):
    """Replace $(cat <<'EOF' ...) outside single quotes, comments, and outer heredocs; fail closed on complex expansions."""
    if "<<" not in text or "$(" not in text:
        return text
    out = []
    index = 0
    in_single = False
    in_double = False
    at_word_start = True
    pending_heredocs = []
    length = len(text)
    while index < length:
        ch = text[index]
        if in_single:
            out.append(ch)
            if ch == "'":
                in_single = False
            index += 1
            at_word_start = False
            continue
        if ch == "\\" and index + 1 < length:
            if text[index + 1] == "\n":
                # Line continuations can split multi-char tokens (<<, $(, ${, $') and desync scanning.
                raise PolicyError("Unsupported line continuation with heredoc")
            out.append(text[index : index + 2])
            index += 2
            at_word_start = False
            continue
        if not in_double and ch == "#" and at_word_start:
            nl = text.find("\n", index)
            end = length if nl == -1 else nl
            out.append(text[index:end])
            index = end
            continue
        if text[index : index + 2] in {"${", "$'", '$"'} or ch == "`":
            raise PolicyError("Unsupported shell expansion or quoting with heredoc")
        if not in_double and ch == "'":
            in_single = True
            out.append(ch)
            index += 1
            at_word_start = False
            continue
        if ch == '"':
            in_double = not in_double
            out.append(ch)
            index += 1
            at_word_start = False
            continue
        if text[index : index + 2] == "$(":
            match = HEREDOC_MESSAGE.match(text, index) or HEREDOC_TAB_MESSAGE.match(text, index)
            if match is None or not _heredoc_body_has_safe_parens(match[3]):
                # Non-heredoc $(...) or unbalanced `)` inside heredoc bodies can close $(...) early in bash 3.2/sh.
                raise PolicyError("Unsupported command substitution with heredoc")
            out.append("$(cat < /dev/null)")
            index = match.end()
            at_word_start = False
            continue
        if not in_double and text[index : index + 3] == "<<<":
            out.append("<<<")
            index += 3
            at_word_start = True
            continue
        if not in_double and text[index : index + 2] == "<<":
            hd_match = HEREDOC_START.match(text, index)
            if hd_match is None:
                raise PolicyError("Unsupported heredoc syntax")
            delim = _parse_heredoc_delimiter(hd_match[2])
            pending_heredocs.append((delim, hd_match[1] == "-"))
            out.append(hd_match[0])
            index = hd_match.end()
            at_word_start = False
            continue
        out.append(ch)
        index += 1
        if not in_double and ch == "\n" and pending_heredocs:
            body, index = _skip_outer_heredocs(text, index, pending_heredocs)
            out.append(body)
            pending_heredocs = []
            at_word_start = True
        elif not in_double:
            at_word_start = ch in " \t\n;|&()<>"
        else:
            at_word_start = False
    if in_single or in_double:
        raise PolicyError("Unterminated quote")
    return "".join(out)


def _update_bracket_depth(depth, value):
    """Track unquoted `[` / `]` balance across tokens so array subscripts cannot hide `<<`."""
    if not isinstance(value, str):
        return depth
    # Nested quotes inside `${...}`, `$(...)`, `$'...'`, `$"..."`, or backticks can desync flat quote tracking;
    # keep counting `[` so `a["${x}"` still opens depth, but refuse to decrement `]` on that token.
    allow_decrement = not any(marker in value for marker in ("${", "$(", "$'", '$"', "`"))
    in_single = False
    in_double = False
    escaped = False
    for ch in value:
        if escaped:
            escaped = False
            continue
        if in_single:
            if ch == "'":
                in_single = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if ch == '"':
            in_double = not in_double
            continue
        if not in_double and ch == "'":
            in_single = True
            continue
        if not in_double:
            if ch == "[":
                depth += 1
            elif ch == "]" and allow_decrement:
                depth = max(0, depth - 1)
    return depth


def parse_shell(text):
    """Return the source that the AST positions refer to, and its nodes."""
    try:
        # bashlex cannot parse a quoted heredoc inside a command substitution.
        text = _replace_command_sub_heredocs(text)
        edits, has_command, start, bracket_depth = [], False, 0, 0
        while start is not None:
            offset, start, redirect, heredocs, prev_token = start, None, None, [], None
            for token in bashlex.tokenizer.tokenizer(text[offset:], bashlex.state.parserstate()):
                kind, begin = token.ttype.name, offset + token.lexpos
                if kind == "LEFT_PAREN" and prev_token is not None and prev_token.ttype.name == "LEFT_PAREN" and prev_token.endlexpos == token.lexpos:
                    # bashlex has no arithmetic-command grammar and misparses `(( 1 << x ))` as a heredoc.
                    raise PolicyError("Unsupported arithmetic command")
                prev_token = token
                bracket_depth = _update_bracket_depth(bracket_depth, token.value)
                if kind in {"LESS_LESS", "LESS_LESS_MINUS"} and bracket_depth:
                    # bash evaluates `<<` inside `a[ 1 << x ]=1` as arithmetic shift, not a heredoc.
                    raise PolicyError("Unsupported array subscript with heredoc")
                if kind in {"TIME", "TIMEOPT"}:
                    # bashlex cannot parse the time keyword; blanks keep positions valid.
                    edits.append((begin, begin + len(token.value), " " * len(token.value)))
                elif kind != "NEWLINE":
                    has_command = True
                if redirect:
                    heredocs.append((*redirect, offset + token.endlexpos, token.value))
                redirect = (begin, kind) if kind in {"LESS_LESS", "LESS_LESS_MINUS"} else None
                if kind == "NEWLINE" and heredocs:
                    start = begin + 1
                    break
            for begin, kind, end, word in heredocs if start is not None else ():
                delimiter = _parse_heredoc_delimiter(word)
                tabs = r"\t*" if kind == "LESS_LESS_MINUS" else ""
                close = re.compile(rf"^{tabs}{re.escape(delimiter)}(?:\n|\Z)", re.MULTILINE).search(text, start)
                if close is None:
                    raise PolicyError("Unterminated heredoc")
                if delimiter != word:
                    # Quoted heredoc bodies are literal text; replace them before parsing.
                    edits.extend([(begin, end, " < /dev/null"), (start, close.end(), "")])
                elif "$" in text[start : close.start()] or "`" in text[start : close.start()]:
                    # bashlex does not parse expansions inside unquoted heredoc bodies.
                    raise PolicyError("Unsupported expansion in unquoted heredoc; quote the delimiter")
                start = close.end()
        # bashlex raises on input that holds no command, such as a lone comment.
        if not has_command:
            return text, []
        for begin, end, replacement in sorted(edits, reverse=True):
            text = text[:begin] + replacement + text[end:]
        return text, bashlex.parse(text)
    except PolicyError:
        raise
    except Exception as error:
        # bashlex reports unsupported syntax through many unrelated exception types.
        raise PolicyError(f"Unsupported shell syntax: {error}") from error


def _is_chdir_flag(wrapper, flag):
    chdir_flags = WRAPPER_CHDIR_FLAGS.get(wrapper, ())
    if not chdir_flags:
        return False
    return (
        flag in chdir_flags
        or any(flag.startswith(opt + "=") for opt in chdir_flags)
        or any(len(opt) == 2 and flag.startswith(opt) and len(flag) > 2 for opt in chdir_flags)
    )


def _strip_line_continuations(raw):
    """Remove POSIX backslash-newline continuations outside single quotes."""
    if "\\\n" not in raw:
        return raw
    out = []
    in_single = False
    in_double = False
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if in_single:
            out.append(ch)
            if ch == "'":
                in_single = False
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            if raw[i + 1] == "\n":
                i += 2
                continue
            out.append(raw[i : i + 2])
            i += 2
            continue
        if ch == '"':
            in_double = not in_double
        elif not in_double and ch == "'":
            in_single = True
        out.append(ch)
        i += 1
    return "".join(out)


def _has_dynamic_syntax(raw):
    """Return True if a shell word contains unescaped `$` or backticks outside single quotes."""
    in_single = False
    in_double = False
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if in_single:
            if ch == "'":
                in_single = False
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == '"':
            in_double = not in_double
            i += 1
            continue
        if not in_double and ch == "'":
            in_single = True
            i += 1
            continue
        if ch in {"$", "`"}:
            return True
        i += 1
    return False


def _comsub_spans(node):
    """Return sorted relative `(start, end)` byte spans of direct child `commandsubstitution` nodes."""
    if node is None:
        return ()
    base = node.pos[0]
    return tuple(
        sorted(
            (p.pos[0] - base, p.pos[1] - base)
            for p in getattr(node, "parts", ())
            if getattr(p, "kind", None) == "commandsubstitution"
        )
    )


def _mask_command_substitutions(text, node):
    """Replace direct child `commandsubstitution` spans in a word/assignment node with `X`."""
    raw = text[node.pos[0] : node.pos[1]]
    spans = _comsub_spans(node)
    if not spans:
        return raw
    out = []
    cursor = 0
    for start, end in spans:
        if start >= cursor:
            out.append(raw[cursor:start])
            out.append("X")
            cursor = end
    out.append(raw[cursor:])
    return "".join(out)


def _decode_token(raw, node=None):
    """Decode one bashlex word span into (word, is_dynamic, cleaned_raw) using POSIX quoting rules."""
    cleaned = _strip_line_continuations(raw)
    if not cleaned:
        raise PolicyError("Unsupported empty word after line continuation")
    if all(ch in " \t\r\n" for ch in cleaned):
        raise PolicyError("Unsupported control whitespace in command")
    spans = _comsub_spans(node) if cleaned == raw else ()
    return _decode_posix_word(cleaned, spans), _has_dynamic_syntax(cleaned), cleaned


ENV_WILDCARD = "*"
ENV_EXEC_WILDCARD = "**"
SHELL_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\+?=")
BLOCKED_SHELL_BUILTINS = {
    "eval", "source", ".", "fc", "hist", "r", "getln", "let", "integer", "float", "nameref", "compgen", "complete",
    "enable", "bind", "sched", "zmodload", "zpty", "autoload", "zformat", "zparseopts", "zregexparse",
    "zstyle", "zle", "bindkey", "vared", "private", "compctl", "compcall", "compadd", "compset",
    "comparguments", "compdescribe", "compfiles", "compgroups", "compquote", "comptags", "comptry", "compvalues",
}
GIT_DANGEROUS_ENV_EXACT = {
    "GIT_EXTERNAL_DIFF", "GIT_EXEC_PATH", "GIT_SEQUENCE_EDITOR", "GIT_EDITOR",
    "GIT_ASKPASS", "GIT_PROXY_COMMAND", "GIT_TEMPLATE_DIR", "HOME", "XDG_CONFIG_HOME",
}
GH_EXEC_ENV = {"GH_CONFIG_DIR", "HOME", "XDG_CONFIG_HOME"}
SHELL_ALWAYS_DANGEROUS_ENV = {
    "SHELLOPTS", "BASHOPTS", "BASH_ENV", "ZDOTDIR", "BASH_EXECUTION_STRING", "BASH_LOADABLES_PATH",
    "PS1", "PS2", "PS3", "PS4", "PROMPT", "RPROMPT", "PROMPT_COMMAND", "NULLCMD", "READNULLCMD",
}
SHELL_INT_VARS = {
    "COLUMNS", "EGID", "ERRNO", "EUID", "FUNCNEST", "GID", "HISTCMD", "HISTSIZE",
    "JOBMAX", "KEYTIMEOUT", "LINENO", "LINES", "LISTMAX", "MAILCHECK", "OPTIND", "RANDOM",
    "SAVEHIST", "SECONDS", "SHLVL", "TMOUT", "TRY_BLOCK_ERROR", "TRY_BLOCK_INTERRUPT", "UID",
    "ZLE_RPROMPT_INDENT",
}
SHELL_TARGET_DANGEROUS_ENV = {"ENV", "FPATH", "fpath", "CDPATH", "cdpath", "HOME", "XDG_CONFIG_HOME"}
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
SIMPLE_BRACED_VAR = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*\}")
SAFE_ZSH_PARAM_FLAGS = set("aAbcCDfFgijkLlnoOpqQrRstUuvVwWzZ@0_I")
PARAM_VAR_PREFIX_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*|\d+|@|\*)(?:\[([^\]]*)\])?(.*)$", re.DOTALL)
UNBRACED_SUB_RE = re.compile(r"^(?:[A-Za-z_][A-Za-z0-9_]*|\d+|[?$#!@*-])(?=\[)")
PARAM_ASSIGN_OP_RE = re.compile(r"^(?:::=|:=|=)")
SAFE_SUBSCRIPT_RE = re.compile(r"^(?:@|\*|[+-]?\d+)$")
SAFE_INT_RE = re.compile(r"^[+-]?\d+$")
SAFE_SLICE_RE = re.compile(r"^:[ \t]*(?:[+-]?\d+(?::[ \t]*[+-]?\d+)?|:[ \t]*[+-]?\d+)$")
SAFE_VAR_TARGET_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\[[+-]?\d+\])?$")
PRINTF_SPEC_RE = re.compile(
    r"%(?:(?P<pos>\d+)\$)?(?P<flags>[-+ #0']*)"
    r"(?P<width>\*(?:\d+\$)?|\d+)?"
    r"(?:\.(?P<prec>\*(?:\d+\$)?|\d+))?"
    r"(?P<len>hh|ll|[hlLjtz])?(?P<conv>[diouxXfFeEgGaAcsbqn%])"
)
NUMERIC_RE = re.compile(r"[+-]?\d+(?:\.\d+)?")


def _scan_word_expansions(raw):
    """Return (has_unquoted_glob_or_brace, is_unsplit) in one quote-aware pass.

    Only treats `{...}` as a brace expansion when an unquoted `,` or `..` appears
    inside braces, so literal placeholders like `repos/{owner}/{repo}` and `{}.bak`
    stay allowed.
    """
    in_single = False
    in_double = False
    saw_bracket = False
    brace_depth = 0
    brace_has_sep = False
    has_glob_or_brace = False
    has_split_expansion = False
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if in_single:
            if ch == "'":
                in_single = False
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == '"':
            in_double = not in_double
            i += 1
            continue
        if not in_double and ch == "'":
            in_single = True
            i += 1
            continue
        if in_double:
            if raw[i : i + 2] in {"$@", "$(", "$'", '$"'} or ch == "`":
                has_split_expansion = True
            elif raw[i : i + 2] == "${":
                braced = SIMPLE_BRACED_VAR.match(raw, i)
                if braced is None:
                    has_split_expansion = True
                else:
                    i = braced.end()
                    continue
        else:
            if ch in {"$", "`"}:
                has_split_expansion = True
            elif ch in {"*", "?"}:
                has_glob_or_brace = True
            elif ch == "[":
                saw_bracket = True
            elif ch == "]" and saw_bracket:
                has_glob_or_brace = True
            elif ch == "{":
                brace_depth += 1
            elif ch == "}" and brace_depth:
                brace_depth -= 1
                if brace_has_sep:
                    has_glob_or_brace = True
                if brace_depth == 0:
                    brace_has_sep = False
            elif brace_depth and (ch == "," or raw[i : i + 2] == ".."):
                brace_has_sep = True
        i += 1
    is_unsplit = not in_single and not in_double and not has_split_expansion and not has_glob_or_brace
    return has_glob_or_brace, is_unsplit


def _has_unquoted_glob_or_brace(raw):
    return _scan_word_expansions(raw)[0]


def _is_unsplit_dynamic_word(raw):
    return _scan_word_expansions(raw)[1]


def _is_control_expansion(token):
    """Return True if a control/flag/subcommand token uses dynamic syntax, globs, or brace expansion."""
    return token[1] or _has_unquoted_glob_or_brace(token[2])


def _require_unsplit_value(token, context):
    """Reject unquoted expansions, globs, or braces in option values that could inject extra arguments."""
    if not _is_unsplit_dynamic_word(token[2]):
        raise PolicyError(f"Quote dynamic {context} value or use a literal")


def _is_wrapper_assignment(flag, after_double_dash=False):
    """Return True if flag is a `name=value` assignment accepted by `env` or `sudo`."""
    if "=" not in flag or flag.startswith("="):
        return False
    return after_double_dash or not flag.startswith("-")


def _record_wrapper_env_assignment(wrapper, token, env_names):
    """Validate an env/sudo NAME=VALUE token and record its variable name."""
    flag, _, raw = token
    if _has_dynamic_syntax(raw.split("=", 1)[0]):
        raise PolicyError(f"Use literal environment names with {wrapper}")
    if not _is_unsplit_dynamic_word(raw):
        raise PolicyError(f"Quote dynamic {wrapper} environment value or use a literal")
    env_names.add(flag.split("=", 1)[0])


def _extract_xargs_replace(flag, value_token=None):
    """Return the xargs placeholder string if flag sets `-I` or `--replace`, else None."""
    if flag == "-I":
        if value_token[1]:
            raise PolicyError("Use a literal xargs replace placeholder")
        return value_token[0]
    if flag == "--replace":
        return "{}"
    if flag.startswith("--replace="):
        return flag.split("=", 1)[1]
    if flag.startswith("-I") and len(flag) > 2:
        return flag[2:]
    return None


def _consume_wrapper_flag(wrapper, flag, tokens, value_flags, opt_value_flags, bool_flags, env_names):
    """Consume one literal wrapper option flag and return any xargs replace placeholder."""
    if flag in value_flags:
        if not tokens:
            raise PolicyError(f"Missing {wrapper} {flag} value")
        val_tok = tokens.pop(0)
        _require_unsplit_value(val_tok, f"{wrapper} {flag}")
        if wrapper == "env" and flag in {"-u", "--unset"}:
            env_names.add(ENV_WILDCARD if val_tok[1] else val_tok[0])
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
    """Consume known wrapper options and return (remaining_tokens, changed_dir, lookup_only, xargs_replace, env_names)."""
    value_flags = WRAPPER_VALUE_FLAGS.get(wrapper, set())
    opt_value_flags = WRAPPER_OPT_VALUE_FLAGS.get(wrapper, set())
    bool_flags = WRAPPER_BOOL_FLAGS.get(wrapper, set())
    accepts_env = wrapper in {"env", "sudo"}
    changed_dir = False
    xargs_replace = None
    env_names = set()
    while tokens and (tokens[0][0].startswith("-") or (accepts_env and _is_wrapper_assignment(tokens[0][0]))):
        tok = tokens.pop(0)
        flag = tok[0]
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
        # env and sudo still accept name=value assignments after `--`, including names starting with `-`.
        while tokens and _is_wrapper_assignment(tokens[0][0], after_double_dash=True):
            _record_wrapper_env_assignment(wrapper, tokens.pop(0), env_names)
    if wrapper in {"timeout", "repeat"} and tokens:
        if _is_control_expansion(tokens[0]):
            raise PolicyError(f"Use a literal {wrapper} count")
        if wrapper == "repeat" and not tokens[0][0].isdigit():
            raise PolicyError("Use a literal non-negative integer repeat count")
        tokens.pop(0)
    return tokens, changed_dir, False, xargs_replace, env_names


def _unwrap_wrappers(tokens):
    """Strip known wrapper binaries and return (unwrapped_tokens, changed_dir, env_names)."""
    tokens = list(tokens)
    saw_xargs = False
    xargs_replace = None
    changed_dir = False
    env_names = set()
    while tokens and not _is_control_expansion(tokens[0]):
        wrapper = Path(tokens[0][0]).name
        if wrapper == "corepack":
            if saw_xargs:
                raise PolicyError("xargs cannot wrap corepack")
            if len(tokens) > 1:
                if _is_control_expansion(tokens[1]):
                    raise PolicyError("Use a literal corepack subcommand")
                if tokens[1][0].startswith("-") and tokens[1][0] not in {"-v", "--version", "-h", "--help"}:
                    raise PolicyError(f"Unsupported corepack option: {tokens[1][0]}")
                delegate_name = Path(tokens[1][0]).name
                delegate_base = delegate_name.split("@", 1)[0] if not delegate_name.startswith("@") else delegate_name
                if delegate_base in COREPACK_DELEGATES:
                    tokens.pop(0)
                    if "@" in delegate_name:
                        tokens[0] = (delegate_base, tokens[0][1], tokens[0][2])
                    continue
            break
        if wrapper not in WRAPPERS:
            break
        tokens.pop(0)
        if saw_xargs:
            # xargs can populate a nested wrapper's executable dynamically via stdin or -I.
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
    if saw_xargs:
        if not tokens:
            raise PolicyError("xargs target command cannot be dynamic")
        if xargs_replace is not None and (not xargs_replace or xargs_replace in tokens[0][0]):
            raise PolicyError("xargs placeholder cannot be used in the target command name")
        if Path(tokens[0][0]).name in XARGS_BLOCKED_TARGETS:
            raise PolicyError("xargs cannot supply dynamic arguments to git, gh, find, HTTP clients, dev servers, or shells")
    return tokens, changed_dir, env_names


def _extract_fish_scripts(tokens):
    scripts = []
    index = 1
    while index < len(tokens):
        tok = tokens[index]
        token = tok[0]
        if _is_control_expansion(tok):
            raise PolicyError("Use literal fish options before commands")
        if token == "--":
            break
        if token in {"-c", "-C", "--command", "--init-command"}:
            if index + 1 >= len(tokens):
                raise PolicyError(f"Missing fish {token} command string")
            if _is_control_expansion(tokens[index + 1]):
                raise PolicyError(f"Use a literal fish {token} command string")
            scripts.append(tokens[index + 1][0])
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
                        scripts.append(tokens[index + 1][0])
                        index += 1
                    else:
                        raise PolicyError(f"Missing fish -{ch} command string")
                    break
            index += 1
            continue
        break
    return scripts


def _norm_shell_opt(name):
    return name.replace("_", "").replace("-", "").lower()


def _enables_export_opt(text):
    norm = _norm_shell_opt(text)
    return "allexport" in norm or "keyword" in norm


def _is_dangerous_shell_opt(text):
    norm = _norm_shell_opt(text)
    return any(opt in norm for opt in ("promptsubst", "promptvars", "globsubst"))


def _extract_posix_shell_scripts(tokens):
    exe = Path(tokens[0][0]).name
    index = 1
    has_c = False
    exports_env = False
    while index < len(tokens):
        tok = tokens[index]
        token = tok[0]
        if _is_control_expansion(tok):
            raise PolicyError(f"Use literal {exe} options before commands")
        if token in {"--", "-"}:
            index += 1
            break
        if token in SHELL_VALUE_OPTIONS:
            if index + 1 < len(tokens):
                _require_unsplit_value(tokens[index + 1], f"{exe} {token}")
                opt_val = tokens[index + 1][0]
                if token in {"-o", "+o"}:
                    if _is_dangerous_shell_opt(opt_val):
                        raise PolicyError(f"Unsupported {exe} option: {opt_val}")
                    if _enables_export_opt(opt_val):
                        exports_env = True
            index += 2
            continue
        if token.startswith("--"):
            if _is_dangerous_shell_opt(token[2:]):
                raise PolicyError(f"Unsupported {exe} option: {token}")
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
                        # Bundled -oc / -Oc varies across bash/sh/zsh; fail closed.
                        raise PolicyError(f"Separate {token} options before shell commands")
                    if index + 1 < len(tokens):
                        _require_unsplit_value(tokens[index + 1], f"{exe} {token}")
                        opt_val = tokens[index + 1][0]
                        if ch == "o":
                            if _is_dangerous_shell_opt(opt_val):
                                raise PolicyError(f"Unsupported {exe} option: {opt_val}")
                            if _enables_export_opt(opt_val):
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
    return [tokens[index][0]], exports_env


def _is_npm_call_flag(tok):
    return tok in {"-c", "--call"} or tok.startswith("--call=") or (tok.startswith("-") and not tok.startswith("--") and "c" in tok[1:])


def _extract_npm_exec_scripts(tokens):
    """Extract shell strings passed to `npx -c`/`--call` or `npm exec`/`exe`/`x`."""
    exe = Path(tokens[0][0]).name
    if exe not in {"npm", "npx"}:
        return []
    sep = next((j for j in range(1, len(tokens)) if tokens[j][0] == "--"), len(tokens))
    head = tokens[1:sep]
    if exe == "npm" and not any(t[0] in {"exec", "exe", "x"} for t in head):
        return []
    value_flags, bool_flags = pkg_exec_option_flags(exe)
    value_flags = value_flags - {"-c", "--call"}
    scripts = []
    i = 0
    while i < len(head):
        tok = head[i][0]
        if exe == "npm" and tok in {"exec", "exe", "x"}:
            i += 1
            continue
        if not tok.startswith("-"):
            break
        if tok in {"-c", "--call"}:
            if i + 1 >= len(head):
                raise PolicyError(f"Missing {exe} {tok} command string")
            if head[i + 1][0].startswith("-") or _is_control_expansion(head[i + 1]):
                raise PolicyError(f"Use a single literal {exe} {tok} command string")
            scripts.append(head[i + 1][0])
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
                if head[i + 1][0].startswith("-") or _is_control_expansion(head[i + 1]):
                    raise PolicyError(f"Use a single literal {exe} -c command string")
                scripts.append(head[i + 1][0])
                i += 1
            else:
                raise PolicyError(f"Missing {exe} -c command string")
            i += 1
            continue
        if tok in value_flags:
            if i + 1 < len(head):
                if head[i + 1][0].startswith("-"):
                    raise PolicyError(f"Missing {exe} {tok} value before {head[i + 1][0]}")
                _require_unsplit_value(head[i + 1], f"{exe} {tok}")
            i += 2
            continue
        next_word = head[i + 1][0] if i + 1 < len(head) else None
        _check_pkg_dangerous_flag(exe, tok, next_word)
        step, matched = step_pkg_option(exe, tok, next_word, set(), bool_flags)
        if matched:
            i += step
            continue
        # Unknown flag without `=` could consume the next token as its value and hide `-c` or dynamic flags.
        for k in range(i + 1, len(head)):
            if _is_npm_call_flag(head[k][0]):
                raise PolicyError(f"Use --flag=value before {exe} -c")
            if _is_control_expansion(head[k]) and (
                k <= i + 2 or head[k - 1][0].startswith("-") or head[k - 1][0] in {"exec", "exe", "x"}
            ):
                raise PolicyError(f"Use --flag=value before dynamic {exe} options")
        break
    return scripts


def _extract_shell_c_scripts(tokens):
    exe = Path(tokens[0][0]).name
    if exe == "fish":
        return _extract_fish_scripts(tokens), False
    if exe in POSIX_SHELLS:
        return _extract_posix_shell_scripts(tokens)
    return _extract_npm_exec_scripts(tokens), False


def _check_git_config_entry(value):
    """Allow only known non-executing inline `git -c` / `--config-env` config keys."""
    key = value.split("=", 1)[0].strip().lower()
    if key in GIT_SAFE_CONFIG_KEYS or key.startswith(GIT_SAFE_CONFIG_PREFIXES):
        return
    raise PolicyError(f"Inline git config key {key} is not allowed")


def _skip_cli_options(tokens, start, value_opts, context, on_option=None):
    """Advance past leading CLI options, failing closed on dynamic/glob/brace flags and unquoted dynamic values."""
    i = start
    while i < len(tokens):
        tok = tokens[i]
        word = tok[0]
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
            key_raw = val_tok[2].split("=", 1)[0] if "=" in val_tok[2] else val_tok[2]
            if _has_dynamic_syntax(key_raw):
                raise PolicyError("Use literal git config keys with -c")
            _check_git_config_entry(val_tok[0])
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
        sub = tokens[sub_idx][0]
        if sub in {"send-pack", "http-push"} or sub.startswith("remote-"):
            raise PolicyError(f"Use explicit git push/fetch instead of git {sub}")
        if sub == "subtree":
            _skip_cli_options(tokens, sub_idx + 1, GIT_SUBTREE_VALUE_OPTS, "git subtree")


def _validate_gh_tokens(tokens):
    sub_idx = _skip_cli_options(tokens, 1, GH_VALUE_OPTS, "gh")
    if sub_idx >= len(tokens):
        return
    sub = tokens[sub_idx][0]
    if sub == "pr":
        action_idx = _skip_cli_options(tokens, sub_idx + 1, GH_VALUE_OPTS, "gh pr")
        if action_idx < len(tokens) and tokens[action_idx][0] == "merge" and any(_is_control_expansion(t) for t in tokens[action_idx + 1 :]):
            raise PolicyError("Use literal arguments with gh pr merge")
    elif sub == "api":
        rest = tokens[sub_idx + 1 :]
        # Allow only a single double-quoted dynamic endpoint GET (no flags or body possible).
        if any(_is_control_expansion(t) for t in rest) and not (len(rest) == 1 and _is_unsplit_dynamic_word(rest[0][2])):
            raise PolicyError("Use literal options and endpoints with gh api")


def _validate_pkg_leading_options(runner, context, tokens, start, value_flags=None, bool_flags=None):
    """Advance past package-runner flags using per-runner arities; fail closed on dynamic subcommands."""
    runner = canonical_pkg_runner(runner)
    if value_flags is None:
        value_flags = PKG_VALUE_FLAGS_BY_RUNNER.get(runner, set())
    if bool_flags is None:
        bool_flags = PKG_BOOL_FLAGS_BY_RUNNER.get(runner, set())
    i = start
    while i < len(tokens):
        tok = tokens[i]
        word = tok[0]
        if _is_control_expansion(tok):
            raise PolicyError(f"Use literal {context} options and subcommand")
        if word == "--":
            next_idx = i + 1
            if next_idx < len(tokens) and _is_control_expansion(tokens[next_idx]):
                raise PolicyError(f"Use literal {context} options and subcommand")
            return next_idx
        next_word = tokens[i + 1][0] if i + 1 < len(tokens) else None
        _check_pkg_dangerous_flag(runner, word, next_word)
        if word in value_flags and i + 1 < len(tokens):
            _require_unsplit_value(tokens[i + 1], f"{context} {word}")
        step, matched = step_pkg_option(runner, word, next_word, value_flags, bool_flags)
        if matched:
            i += step
            continue
        if word.startswith("-"):
            # Unknown leading flag may be boolean or take one value; check after every matching subcommand and fallback.
            tail = tokens[i + 1 :]
            for idx, item in enumerate(tail):
                if item[0] in PKG_RUN_SUBCOMMANDS:
                    _validate_pkg_leading_options(runner, context, tokens, i + 1 + idx + 1)
                elif item[0] in PKG_EXEC_SUBCOMMANDS:
                    ex_val, ex_bool = pkg_exec_option_flags(runner, item[0])
                    _validate_pkg_leading_options(runner, context, tokens, i + 1 + idx + 1, ex_val, ex_bool)
            j = i + 1
            if j < len(tokens) and _is_control_expansion(tokens[j]):
                raise PolicyError(f"Use --flag=value before dynamic {context} subcommands")
            if j < len(tokens) and not tokens[j][0].startswith("-"):
                j += 1
            _validate_pkg_leading_options(runner, context, tokens, j, value_flags, bool_flags)
            return len(tokens)
        return i
    return i


def _pnpm_trailing_scan_end(tokens, start_idx, sep):
    """Return the index up to which trailing pnpm rc/config flags should be scanned (stopping only at exec/dlx)."""
    cands = [idx for idx in pkg_candidate_subcommands("pnpm", tokens, start_idx) if idx < sep]
    if not cands or any(tokens[idx][0] in PNPM_BUILTIN_SUBCOMMANDS for idx in cands):
        return sep
    end = 0
    for idx in cands:
        word = tokens[idx][0]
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
        sep = next((i for i in range(1, len(tokens)) if tokens[i][0] == "--"), len(tokens))
        scan_end = _pnpm_trailing_scan_end(tokens, 1, sep) if exe == "pnpm" else sep
        for i in range(1, scan_end):
            next_word = tokens[i + 1][0] if i + 1 < scan_end else None
            _check_pkg_dangerous_flag(exe, tokens[i][0], next_word)
    if exe in PKG_RUNNERS:
        sub_idx = _validate_pkg_leading_options(exe, exe, tokens, 1)
        if sub_idx < len(tokens) and tokens[sub_idx][0] in PKG_RUN_SUBCOMMANDS:
            script_idx = _validate_pkg_leading_options(exe, f"{exe} {tokens[sub_idx][0]}", tokens, sub_idx + 1)
            if script_idx < len(tokens) and _is_control_expansion(tokens[script_idx]):
                raise PolicyError(f"Use a literal {exe} run script name")
        elif sub_idx < len(tokens) and tokens[sub_idx][0] in PKG_EXEC_SUBCOMMANDS:
            sub = tokens[sub_idx][0]
            ex_val, ex_bool = pkg_exec_option_flags(exe, sub)
            _validate_pkg_leading_options(exe, f"{exe} {sub}", tokens, sub_idx + 1, ex_val, ex_bool)
    elif exe in NPX_RUNNERS:
        ex_val, ex_bool = pkg_exec_option_flags(exe)
        _validate_pkg_leading_options(exe, exe, tokens, 1, ex_val, ex_bool)
    elif exe in DIRECT_DEV_SERVERS:
        _skip_cli_options(tokens, 1, set(), exe)


def _validate_dynamic_control_tokens(tokens):
    """Fail closed when dynamic expansions, globs, or braces obscure policy-checked options or subcommands."""
    exe = Path(tokens[0][0]).name
    if exe == "git":
        _validate_git_tokens(tokens)
    elif exe == "gh":
        _validate_gh_tokens(tokens)
    elif exe in PKG_RUNNERS or exe in NPX_RUNNERS or exe in DIRECT_DEV_SERVERS:
        _validate_runner_tokens(exe, tokens)


def _scan_pkg_pre_flags(runner, tokens, end_idx, start=1):
    """Inspect pre-subcommand runner flags for chdir (`-C`/`--dir`/`--cwd`/`--prefix`) and pnpm shell-mode."""
    runner = canonical_pkg_runner(runner)
    value_flags = PKG_VALUE_FLAGS_BY_RUNNER.get(runner, set())
    bool_flags = PKG_BOOL_FLAGS_BY_RUNNER.get(runner, set())
    changed_dir = False
    shell_mode = False
    i = start
    while i < end_idx:
        word = tokens[i][0]
        next_word = tokens[i + 1][0] if i + 1 < end_idx else None
        if _is_pkg_chdir_flag(runner, word):
            changed_dir = True
        if runner == "pnpm" and _is_pnpm_shell_mode_flag(word):
            shell_mode = True
        step, matched = step_pkg_option(runner, word, next_word, value_flags, bool_flags)
        i += step if matched else 1
    return changed_dir, shell_mode


def _expand_pkg_exec_tail(runner, sub, tokens, start_idx, depth, initial_shell_mode=False):
    """Expand the command executed after a package-runner exec/x/dlx subcommand or npx/bunx/pnpx."""
    runner = canonical_pkg_runner(runner)
    context = runner if runner == sub else f"{runner} {sub}"
    changed_dir = False
    if runner == "bun" and sub == "exec":
        value_flags = BUN_EXEC_VALUE_FLAGS
        bool_flags = PKG_BOOL_FLAGS_BY_RUNNER["bun"]
        i = start_idx
        while i < len(tokens) and tokens[i][0].startswith("-"):
            tok = tokens[i]
            word = tok[0]
            if _is_control_expansion(tok):
                raise PolicyError("Use literal bun exec options and command string")
            if word == "--":
                i += 1
                break
            next_word = tokens[i + 1][0] if i + 1 < len(tokens) else None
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
        return commands(tokens[i][0], depth + 1), changed_dir

    value_flags, bool_flags = pkg_exec_option_flags(runner, sub)
    shell_mode = initial_shell_mode
    i = start_idx
    while i < len(tokens):
        tok = tokens[i]
        word = tok[0]
        if _is_control_expansion(tok):
            raise PolicyError(f"Use literal {context} options and command")
        if word == "--":
            i += 1
            break
        if not word.startswith("-"):
            break
        next_word = tokens[i + 1][0] if i + 1 < len(tokens) else None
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
        script = rest[0][0] if len(rest) == 1 else " ".join(t[0] for t in rest)
        return commands(script, depth + 1), changed_dir
    return _expand_parsed_command(rest, depth + 1), changed_dir


_PNPM_ALWAYS_EXPAND_NAMES = {
    "exec", "dlx", "recursive", "multi", "m", "with", "rm", "git", "gh", "find", "corepack",
    "curl", "wget", *POSIX_SHELLS, "fish", *WRAPPERS, *PKG_RUNNERS, *NPX_RUNNERS,
}


def _expand_pnpm_after(tokens, start_idx, context, depth, pre_chdir, pre_shell):
    """Validate and expand pnpm subcommands starting after flags at `start_idx`."""
    _validate_pkg_leading_options("pnpm", context, tokens, start_idx)
    expanded = []
    changed_dir = pre_chdir
    cands = pkg_candidate_subcommands("pnpm", tokens, start_idx)
    first_is_builtin = bool(cands) and tokens[cands[0]][0] in PNPM_BUILTIN_SUBCOMMANDS
    for pos, cand_idx in enumerate(cands):
        sub_word = tokens[cand_idx][0]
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
    """Expand pnpm exec/dlx, recursive/multi/m, with <ver>, or direct non-builtin PATH fallback commands."""
    if sub_idx >= len(tokens):
        return [], pre_chdir
    sub = tokens[sub_idx][0]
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
    """Expand nested commands executed by `npx`, `pnpx`, `npm exec`/`x`, `pnpm` (exec/dlx/recursive/with/direct), `yarn` `exec`/`dlx`, `bun exec`/`x`/`run`, and `bunx`."""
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
        sub = tokens[sub_idx][0]
        if sub not in allowed_subs:
            return [], False
        entries, tail_chdir = _expand_pkg_exec_tail(runner, sub, tokens, sub_idx + 1, depth, pre_shell)
        return entries, pre_chdir or tail_chdir
    # Unknown leading flag before subcommand: expand every matching exec/x/dlx/run position.
    expanded = []
    changed_dir = False
    for idx in range(1, len(tokens)):
        if tokens[idx][0] in allowed_subs:
            pre_chdir, pre_shell = _scan_pkg_pre_flags(runner, tokens, idx)
            entries, tail_chdir = _expand_pkg_exec_tail(runner, tokens[idx][0], tokens, idx + 1, depth, pre_shell)
            expanded.extend(entries)
            changed_dir |= pre_chdir or tail_chdir
    return expanded, changed_dir


def _expand_nested_commands(tokens, depth, shell=None):
    exe = Path(tokens[0][0]).name
    nested_commands = []
    scripts, exports_env = _extract_shell_c_scripts(tokens)
    child_shell = exe if exe in POSIX_SHELLS else shell
    for script in scripts:
        nested_commands.extend(commands(script, depth + 1, shell=child_shell))
    pkg_nested, nested_changed_dir = _expand_pkg_exec_nested(exe, tokens, depth)
    nested_commands.extend(pkg_nested)
    if exe == "find":
        i = 1
        while i < len(tokens):
            tok = tokens[i]
            word = tok[0]
            if word in {"-exec", "-execdir", "-ok", "-okdir"}:
                if word in {"-execdir", "-okdir"}:
                    nested_changed_dir = True
                end = next((j for j in range(i + 1, len(tokens)) if tokens[j][0] in {";", "+"}), len(tokens))
                if end == len(tokens):
                    raise PolicyError("Missing find -exec terminator")
                slice_tokens = tokens[i + 1 : end]
                if any(t[0] in {"-exec", "-execdir", "-ok", "-okdir"} for t in slice_tokens):
                    raise PolicyError("Use explicit terminators for find -exec")
                exp_tokens = [t for t in slice_tokens if _is_control_expansion(t)]
                if len(exp_tokens) >= 2 or any(not _is_unsplit_dynamic_word(t[2]) for t in exp_tokens):
                    raise PolicyError("Use literal arguments inside find -exec")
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
    """Reject inline, wrapper, or exported GIT_* / GH_* / shell / pkg config overrides that alter execution or targets."""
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


def _validate_int_var_assignment(var, rhs_raw, context):
    """Reject non-integer or dynamic assignments to built-in shell integer variables (bash/zsh evaluate RHS as math)."""
    if var not in SHELL_INT_VARS:
        return
    if _has_dynamic_syntax(rhs_raw):
        raise PolicyError(f"Dynamic assignment to built-in integer variable {var} ({context}) cannot be checked safely")
    val = _decode_posix_word(rhs_raw)
    if not SAFE_INT_RE.fullmatch(val):
        raise PolicyError(f"Non-integer assignment to built-in integer variable {var} ({context}) cannot be checked safely")


def _validate_var_target(name, is_dynamic, context, allow_int_var=False):
    """Reject dynamic targets, non-integer bracketed subscripts, or runtime writes to built-in integer variables."""
    if is_dynamic:
        raise PolicyError(f"Dynamic {context} variable target cannot be checked safely")
    if ("[" in name or "]" in name) and not SAFE_VAR_TARGET_RE.fullmatch(name):
        raise PolicyError(f"Non-integer array subscript in {context} target cannot be checked safely")
    base = name.split("[", 1)[0]
    if not allow_int_var and base in SHELL_INT_VARS:
        raise PolicyError(f"Runtime assignment to built-in integer variable {base} ({context}) cannot be checked safely")


def _is_blocked_typeset(tokens):
    """Return True if `typeset`/`declare`/`local`/`readonly`/`export` uses autoload, numeric-eval, or unsafe target syntax."""
    flag_chars = set()
    after_dd = False
    has_non_flag = False
    for t in tokens[1:]:
        word = t[0]
        if not after_dd and word == "--":
            after_dd = True
            continue
        if not after_dd and word.startswith("-"):
            if _is_control_expansion(t):
                return True
            if not word.startswith("--"):
                flag_chars.update(word[1:])
            continue
        has_non_flag = True
        lhs = word.split("=", 1)[0].rstrip("+")
        raw_lhs = t[2].split("=", 1)[0] if "=" in t[2] else t[2]
        if _has_dynamic_syntax(raw_lhs) or ("=" not in word and _is_control_expansion(t)):
            return True
        if ("[" in lhs or "]" in lhs) and not SAFE_VAR_TARGET_RE.fullmatch(lhs):
            return True
        if "=" in word and lhs in SHELL_INT_VARS:
            raw_rhs = t[2].split("=", 1)[1] if "=" in t[2] else word.split("=", 1)[1]
            _validate_int_var_assignment(lhs, raw_rhs, tokens[0][0])
    if "i" in flag_chars or ("n" in flag_chars and Path(tokens[0][0]).name != "export"):
        return True
    if (flag_chars & {"F", "E", "s", "X", "h"}) and has_non_flag:
        return True
    return "f" in flag_chars and ("u" in flag_chars or "M" in flag_chars)


def _is_blocked_numeric_builtin(tokens):
    """Reject non-integer/dynamic arguments to `exit`/`return`/`shift`/`break`/`continue` (zsh evaluates them as math)."""
    args = tokens[2:] if len(tokens) > 1 and tokens[1][0] == "--" else tokens[1:]
    for tok in args:
        if tok[2] in {"$?", '"$?"'}:
            continue
        if _is_control_expansion(tok) or not tok[0].isdigit():
            return True
    return False


def _is_non_numeric_arg(tok):
    return _is_control_expansion(tok) or not NUMERIC_RE.fullmatch(tok[0])


def _skip_ansi_c_quote(raw, start_idx):
    """Return index of the closing `'` for an ANSI-C `$'...'` starting at `start_idx` (index of `$`), or len(raw)."""
    i = start_idx + 2
    n = len(raw)
    while i < n:
        if raw[i] == "\\" and i + 1 < n:
            i += 2
            continue
        if raw[i] == "'":
            return i
        i += 1
    return n


def _decode_posix_word(raw, cs_spans=()):
    """Decode a POSIX shell word (unescaping `\\$`/`` \\` `` in double quotes and handling nested `${...}` / `$'...'`)."""
    span_map = dict(cs_spans) if cs_spans else None
    out = []
    in_single = False
    in_double = False
    i = 0
    n = len(raw)
    while i < n:
        if not in_single and span_map and i in span_map:
            end = span_map[i]
            out.append(raw[i:end])
            i = end
            continue
        ch = raw[i]
        if in_single:
            if ch == "'":
                in_single = False
            else:
                out.append(ch)
            i += 1
            continue
        if in_double:
            if ch == "\\" and i + 1 < n and raw[i + 1] in {'"', "\\", "$", "`"}:
                out.append(raw[i + 1])
                i += 2
                continue
            if ch == "$" and i + 1 < n and raw[i + 1] == "{":
                close = _find_matching_brace(raw, i + 1, outer_double=True)
                if close >= n:
                    raise PolicyError("Unterminated parameter expansion")
                out.append(raw[i : close + 1])
                i = close + 1
                continue
            if ch == '"':
                in_double = False
            else:
                out.append(ch)
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            out.append(raw[i + 1])
            i += 2
            continue
        if ch == "$" and i + 1 < n and raw[i + 1] == "'":
            close = _skip_ansi_c_quote(raw, i)
            if close >= n:
                raise PolicyError("Unterminated ANSI-C quotation")
            out.append(raw[i : close + 1])
            i = close + 1
            continue
        if ch == "$" and i + 1 < n and raw[i + 1] == "{":
            close = _find_matching_brace(raw, i + 1, outer_double=False)
            if close >= n:
                raise PolicyError("Unterminated parameter expansion")
            out.append(raw[i : close + 1])
            i = close + 1
            continue
        if ch == "'":
            in_single = True
        elif ch == '"':
            in_double = True
        else:
            out.append(ch)
        i += 1
    if in_single or in_double:
        raise PolicyError("No closing quotation")
    return "".join(out)


def _printf_math_args_unsafe(fmt, arg_tokens):
    """Return True if any numeric conversion or `*` width/precision slot binds to a non-literal/non-numeric argument."""
    if not arg_tokens:
        return False
    # Zsh decodes `\uXXXX` / `\UXXXXXXXX` escapes in printf format strings before specifier parsing (e.g. `\u0025d` -> `%d`).
    if ("\\u" in fmt or "\\U" in fmt) and any(_is_non_numeric_arg(a) for a in arg_tokens):
        return True
    if "%" not in fmt:
        return False
    seq_slots = []
    pos_numeric = set()
    max_pos = 0
    used_pos = False
    used_seq = False
    cursor = 0
    while True:
        pct = fmt.find("%", cursor)
        if pct == -1:
            break
        match = PRINTF_SPEC_RE.match(fmt, pct)
        if not match:
            return any(_is_non_numeric_arg(a) for a in arg_tokens)
        cursor = match.end()
        conv = match.group("conv")
        if conv == "%":
            continue
        for star_part in (match.group("width"), match.group("prec")):
            if star_part and star_part.startswith("*"):
                if "$" in star_part:
                    used_pos = True
                    p = int(star_part[1:-1])
                    if p <= 0:
                        return True
                    max_pos = max(max_pos, p)
                    pos_numeric.add(p - 1)
                else:
                    used_seq = True
                    seq_slots.append(True)
        is_num = conv in "diouxXfFeEgGaA"
        pos_str = match.group("pos")
        if pos_str:
            used_pos = True
            p = int(pos_str)
            if p <= 0:
                return True
            max_pos = max(max_pos, p)
            if is_num:
                pos_numeric.add(p - 1)
        else:
            used_seq = True
            seq_slots.append(is_num)
    if used_pos and used_seq:
        return any(_is_non_numeric_arg(a) for a in arg_tokens)
    if pos_numeric and max_pos > 0:
        return any((idx % max_pos) in pos_numeric and _is_non_numeric_arg(arg) for idx, arg in enumerate(arg_tokens))
    if seq_slots and any(seq_slots):
        return any(seq_slots[idx % len(seq_slots)] and _is_non_numeric_arg(arg) for idx, arg in enumerate(arg_tokens))
    return False


def _is_blocked_print_or_printf(exe, tokens):
    """Reject zsh `print -P`, dynamic leading flags, and numeric format specifiers with non-literal args."""
    val_chars = {"f", "u", "C", "x", "X", "v"} if exe == "print" else {"v"}
    fmt_str = None
    fmt_tok = None
    ended_opts = False
    i = 1
    while i < len(tokens) and tokens[i][0].startswith("-"):
        tok = tokens[i]
        word = tok[0]
        if word in {"--", "-"}:
            ended_opts = True
            i += 1
            break
        if _is_control_expansion(tok):
            return True
        if word.startswith("--"):
            i += 1
            continue
        chars = word[1:]
        step = 1
        for pos, ch in enumerate(chars):
            rem = chars[pos + 1 :]
            if exe == "print" and ch == "P":
                return True
            if ch in val_chars:
                if ch == "f" and exe == "print":
                    if rem:
                        fmt_str = rem
                        fmt_tok = None
                    else:
                        fmt_tok = tokens[i + 1] if i + 1 < len(tokens) else None
                        fmt_str = None
                if not rem:
                    step = 2
                break
        i += step
    if exe == "print" and not ended_opts and i < len(tokens) and _is_control_expansion(tokens[i]):
        return True
    if exe == "printf":
        if i >= len(tokens):
            return False
        fmt_tok = tokens[i]
        fmt_str = None
        arg_tokens = tokens[i + 1 :]
    else:
        arg_tokens = tokens[i:]
    if fmt_str is None:
        if fmt_tok is None:
            return False
        if _is_control_expansion(fmt_tok) and arg_tokens:
            return True
        fmt_str = fmt_tok[0]
    return _printf_math_args_unsafe(fmt_str, arg_tokens)


def _is_blocked_read_math(tokens, shell=None):
    """Reject dynamic or math-expression arguments to `read -t`/`-k` which zsh/ksh evaluate in arithmetic context."""
    i = 1
    while i < len(tokens):
        tok = tokens[i]
        word = tok[0]
        if word == "--" or not word.startswith("-") or len(word) == 1:
            break
        if word.startswith("--"):
            i += 1
            continue
        if _is_control_expansion(tok):
            return True
        chars = word[1:]
        step = 1
        for pos, ch in enumerate(chars):
            rem = chars[pos + 1 :]
            if ch in {"t", "k"}:
                if rem:
                    if not NUMERIC_RE.fullmatch(rem):
                        return True
                elif i + 1 < len(tokens):
                    nxt = tokens[i + 1]
                    if _is_control_expansion(nxt):
                        return True
                    is_math_timeout = (
                        (shell == "ksh" and ch == "t")
                        or (nxt[0] and nxt[0][0] in "0123456789+-.")
                        or (ch == "t" and shell != "zsh" and i + 2 < len(tokens) and not nxt[0].startswith("-"))
                    )
                    if is_math_timeout:
                        if not NUMERIC_RE.fullmatch(nxt[0]):
                            return True
                        step = 2
                break
            if ch in {"a", "A"}:
                if not rem and i + 1 < len(tokens) and not tokens[i + 1][0].startswith("-"):
                    step = 2
                break
            if ch == "p":
                if not rem and shell != "ksh" and i + 1 < len(tokens) and not tokens[i + 1][0].startswith("-"):
                    step = 2
                break
            if ch in {"d", "i"}:
                if not rem:
                    step = 2
                break
            if ch in {"n", "N", "u"}:
                if not rem and i + 1 < len(tokens) and NUMERIC_RE.fullmatch(tokens[i + 1][0]):
                    step = 2
                break
        i += step
    return False


INT_TEST_OPS = {"-eq", "-ne", "-lt", "-le", "-gt", "-ge"}
BINARY_TEST_OPS = {"=", "==", "!=", "<", ">", *INT_TEST_OPS, "-ef", "-nt", "-ot"}
UNARY_TEST_OPS = {
    "-b", "-c", "-d", "-e", "-f", "-g", "-G", "-h", "-k", "-L",
    "-n", "-N", "-O", "-p", "-r", "-s", "-S", "-u", "-v", "-w", "-x", "-z", "-R",
}
SAFE_TEST_DYNAMIC_INTS = {"$?", '"$?"', "$#", '"$#"'}
SLEEP_DURATION_RE = re.compile(r"^\d+(?:\.\d+)?[smhd]?$")


def _is_unsafe_int_test_operand(tok, strict_dynamic):
    if _is_control_expansion(tok):
        return strict_dynamic and tok[2] not in SAFE_TEST_DYNAMIC_INTS
    return not SAFE_INT_RE.fullmatch(tok[0])


def _is_blocked_test_math(exe, tokens, shell=None):
    """Reject zsh `test -t` non-integer operands, ksh/non-integer `-eq`/`-lt` operands, and dynamic test operators."""
    args = tokens[1:-1] if exe == "[" and len(tokens) > 1 and tokens[-1][0] == "]" else tokens[1:]
    i = 0
    while i < len(args):
        # Check literal binary comparisons first so `[ -t = "$x" ]` / `[ ! = foo ]` treat LHS as a string operand.
        if i + 2 < len(args) and args[i + 1][0] in BINARY_TEST_OPS:
            if args[i + 1][0] in INT_TEST_OPS and any(
                _is_unsafe_int_test_operand(op, strict_dynamic=(shell == "ksh")) for op in (args[i], args[i + 2])
            ):
                return True
            i += 3
            continue
        word = args[i][0]
        if word in {"!", "(", ")", "-a", "-o"}:
            i += 1
            continue
        # Only treat `args[i + 1]` as a dynamic binary operator over a unary flag when `args[i + 2]` is not a combinator.
        is_dyn_binary = (
            i + 2 < len(args)
            and _is_control_expansion(args[i + 1])
            and args[i + 2][0] not in {"-a", "-o", ")"}
        )
        if not is_dyn_binary:
            if word == "-t" and i + 1 < len(args):
                op = args[i + 1]
                if _is_control_expansion(op) or not SAFE_INT_RE.fullmatch(op[0]):
                    return True
                i += 2
                continue
            if word in UNARY_TEST_OPS and i + 1 < len(args):
                i += 2
                continue
        if i + 2 < len(args) and _is_control_expansion(args[i + 1]):
            if any(_is_unsafe_int_test_operand(op, strict_dynamic=True) for op in (args[i], args[i + 2])):
                return True
            i += 3
            continue
        if i + 1 < len(args) and _is_control_expansion(args[i]) and args[i + 1][0] not in {"-a", "-o", ")"}:
            if _is_unsafe_int_test_operand(args[i + 1], strict_dynamic=True):
                return True
            i += 2
            continue
        i += 1
    return False


def _is_blocked_ulimit(tokens):
    """Reject dynamic or non-integer limit operands to `ulimit` (ksh evaluates them in arithmetic context)."""
    for tok in tokens[1:]:
        word = tok[0]
        if word == "--":
            continue
        if word.startswith("-") and not _is_control_expansion(tok):
            continue
        if _is_control_expansion(tok):
            return True
        if word not in {"unlimited", "soft", "hard"} and not SAFE_INT_RE.fullmatch(word):
            return True
    return False


def _is_blocked_shell_builtin(exe, tokens, shell=None):
    if exe in BLOCKED_SHELL_BUILTINS:
        return True
    if exe == "trap" and len(tokens) > 1:
        return True
    if exe == "alias" and any("=" in t[0] or _is_control_expansion(t) for t in tokens[1:]):
        return True
    if exe == "functions" and any(t[0].startswith(("-", "+")) or _is_control_expansion(t) for t in tokens[1:]):
        return True
    if exe in {"print", "printf"} and _is_blocked_print_or_printf(exe, tokens):
        return True
    if exe == "read" and _is_blocked_read_math(tokens, shell=shell):
        return True
    if exe in {"test", "["} and _is_blocked_test_math(exe, tokens, shell=shell):
        return True
    if exe == "ulimit" and _is_blocked_ulimit(tokens):
        return True
    if exe == "sleep" and shell == "ksh" and any(
        _is_control_expansion(t) or not SLEEP_DURATION_RE.fullmatch(t[0]) for t in tokens[1:] if t[0] != "--"
    ):
        return True
    if exe in {"exit", "return", "shift", "break", "continue"} and _is_blocked_numeric_builtin(tokens):
        return True
    if exe in {"set", "setopt", "unsetopt", "emulate", "shopt"} and any(_is_dangerous_shell_opt(t[0]) for t in tokens[1:]):
        return True
    if exe in {"typeset", "declare", "local", "readonly", "export"} and _is_blocked_typeset(tokens):
        return True
    if exe == "emulate" and any(
        t[0] == "-c" or (t[0].startswith("-") and not t[0].startswith("--") and "c" in t[0][1:]) or _is_control_expansion(t)
        for t in tokens[1:]
    ):
        return True
    return exe == "hash" and any(
        "=" in t[0] or _is_control_expansion(t) or (t[0].startswith("-") and not t[0].startswith("--") and "p" in t[0][1:])
        for t in tokens[1:]
    )


def _expand_parsed_command(raw_tokens, depth, prefix_env=(), script_env=None, shell=None):
    if depth > 8:
        raise PolicyError("Shell nesting exceeds the supported limit")
    tokens, changed_dir, wrapper_env = _unwrap_wrappers(raw_tokens)
    env_names = set(prefix_env) | wrapper_env
    if not tokens:
        return []
    exe = Path(tokens[0][0]).name
    if (
        _is_control_expansion(tokens[0])
        or tokens[0][2].startswith("=")
        or "$" in tokens[0][0]
        or "`" in tokens[0][0]
        or _is_blocked_shell_builtin(exe, tokens, shell=shell)
    ):
        raise PolicyError("Dynamic shell execution cannot be checked; use a literal command")
    if script_env is not None:
        _collect_script_env(tokens, script_env, shell=shell)
    _validate_dynamic_control_tokens(tokens)
    nested, nested_exports_env, nested_changed_dir = _expand_nested_commands(tokens, depth, shell=shell)
    changed_dir |= nested_changed_dir
    if nested_exports_env:
        env_names.add(ENV_EXEC_WILDCARD)
    words = [word for word, _, _ in tokens]
    entries = [*nested, words]
    if changed_dir and any(Path(entry[0]).name in {"git", "gh"} for entry in entries):
        raise PolicyError("Run git or gh directly in the target repository without env -C, sudo -D, or chdir flags")
    _check_env_overrides(entries, env_names)
    return entries


def _record_assigned_var(tok, script_env, context="shell builtin"):
    lhs = tok[0].split("?", 1)[0].split("=", 1)[0].rstrip("+")
    _validate_var_target(lhs, _is_control_expansion(tok), context)
    script_env.add(lhs.split("[", 1)[0])


def _find_matching_paren(raw, open_idx):
    """Return index of `)` closing `$(` at `open_idx`, respecting quotes, `$'...'`, backticks, and `#` comments."""
    depth = 1
    in_single = False
    in_double = False
    in_backtick = False
    at_word_start = True
    i = open_idx + 1
    n = len(raw)
    while i < n:
        ch = raw[i]
        if in_single:
            if ch == "'":
                in_single = False
            i += 1
            at_word_start = False
            continue
        if in_backtick:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "`":
                in_backtick = False
            i += 1
            at_word_start = False
            continue
        if ch == "\\" and i + 1 < n:
            i += 2
            at_word_start = False
            continue
        if not in_double and ch == "#" and at_word_start:
            nl = raw.find("\n", i)
            i = n if nl == -1 else nl + 1
            at_word_start = True
            continue
        if not in_double and ch == "$" and i + 1 < n and raw[i + 1] == "'":
            close = _skip_ansi_c_quote(raw, i)
            i = close + 1 if close < n else n
            at_word_start = False
            continue
        if ch == '"':
            in_double = not in_double
            i += 1
            at_word_start = False
            continue
        if not in_double and ch == "'":
            in_single = True
            i += 1
            at_word_start = False
            continue
        if ch == "`":
            in_backtick = True
            i += 1
            at_word_start = False
            continue
        if ch == "$" and i + 1 < n and raw[i + 1] == "{":
            close = _find_matching_brace(raw, i + 1, outer_double=in_double)
            i = close + 1 if close < n else n
            at_word_start = False
            continue
        if not in_double:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    return i
            at_word_start = ch in " \t\n;|&()"
        else:
            if ch == "$" and i + 1 < n and raw[i + 1] == "(":
                inner_end = _find_matching_paren(raw, i + 1)
                i = inner_end + 1 if inner_end < n else n
                continue
            at_word_start = False
        i += 1
    return n


def _find_closing_backtick(raw, open_idx):
    """Return index of closing unescaped `` ` `` starting at `open_idx`, or len(raw)."""
    i = open_idx + 1
    n = len(raw)
    while i < n:
        if raw[i] == "\\" and i + 1 < n:
            i += 2
            continue
        if raw[i] == "`":
            return i
        i += 1
    return n


def _unescape_backtick_body(body, in_double=False):
    """Unescape POSIX backtick escapes (`\\`, `` \\` ``, `\\$`, and `\\"` when inside double quotes)."""
    targets = {"\\", "`", "$", '"'} if in_double else {"\\", "`", "$"}
    out = []
    i = 0
    n = len(body)
    while i < n:
        if body[i] == "\\" and i + 1 < n and body[i + 1] in targets:
            out.append(body[i + 1])
            i += 2
            continue
        out.append(body[i])
        i += 1
    return "".join(out)


def _find_matching_brace(raw, open_idx, outer_double=False):
    """Return index of the `}` closing `${` at `open_idx`, or len(raw) if unmatched.

    When `outer_double` is True (inside double-quoted `"${...}"`), single quotes are literal and do
    not suppress `}` or nested expansions, while nested `"..."`, `$(...)`, and `` `...` `` are respected.
    """
    depth = 1
    in_single = False
    in_double = False
    i = open_idx + 1
    n = len(raw)
    while i < n:
        ch = raw[i]
        if in_single:
            if ch == "'":
                in_single = False
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == '"':
            in_double = not in_double
            i += 1
            continue
        if not outer_double and not in_double and ch == "$" and i + 1 < n and raw[i + 1] == "'":
            close = _skip_ansi_c_quote(raw, i)
            i = close + 1 if close < n else n
            continue
        if not outer_double and not in_double and ch == "'":
            in_single = True
            i += 1
            continue
        if ch == "$" and i + 1 < n:
            if raw[i + 1] == "(":
                end = _find_matching_paren(raw, i + 1)
                i = end + 1 if end < n else n
                continue
            if raw[i + 1] == "{":
                depth += 1
                i += 2
                continue
        if ch == "`":
            end = _find_closing_backtick(raw, i)
            i = end + 1 if end < n else n
            continue
        if not in_double and ch == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return n


def _find_zsh_param_flags_end(expr, outer_double=False):
    """Return (close_idx, saw_unsafe_flag) for zsh `${(flags)...}`, failing closed on odd backslash escapes before delimiters."""
    del outer_double
    pairs = {"(": ")", "[": "]", "{": "}", "<": ">"}
    saw_unsafe = False
    i = 1
    n = len(expr)
    while i < n:
        ch = expr[i]
        if ch == ")":
            return i, saw_unsafe
        if ch not in SAFE_ZSH_PARAM_FLAGS:
            saw_unsafe = True
        if ch in {"g", "j", "s", "Z", "_", "I", "l", "r"}:
            max_groups = 3 if ch in {"l", "r"} else 1
            is_math_first = ch in {"l", "r", "I"}
            i += 1
            if i >= n:
                return -1, saw_unsafe
            open_delim = expr[i]
            close_delim = pairs.get(open_delim, open_delim)
            for grp in range(max_groups):
                if grp > 0 and (i >= n or expr[i] != open_delim):
                    break
                i += 1
                j = expr.find(close_delim, i)
                if j == -1:
                    return -1, saw_unsafe
                # Count consecutive backslashes before `close_delim`: an odd count can escape the delimiter in zsh.
                bs = 0
                k = j - 1
                while k >= i and expr[k] == "\\":
                    bs += 1
                    k -= 1
                if bs % 2 == 1:
                    saw_unsafe = True
                if grp == 0 and is_math_first and not SAFE_INT_RE.fullmatch(expr[i:j]):
                    saw_unsafe = True
                i = j + 1
            continue
        i += 1
    return -1, saw_unsafe


def _validate_param_subscript_chain(rest):
    """Validate any chained `[sub]` suffixes at the start of `rest` and return the remaining tail."""
    while rest.startswith("["):
        close = rest.find("]", 1)
        if close == -1:
            raise PolicyError("Malformed array subscript inside parameter expansion")
        sub = rest[1:close]
        if not SAFE_SUBSCRIPT_RE.fullmatch(sub):
            raise PolicyError("Dynamic array subscript inside parameter expansion cannot be checked safely")
        rest = rest[close + 1 :]
    return rest


def _record_param_expr_assignment(expr, target_env, outer_double=False):
    """Allowlist safe `${...}` shapes: reject eval/indirect/glob flags, nested/quoted forms, and dynamic subscripts/slices."""
    body = expr
    if expr.startswith("("):
        flag_end, saw_unsafe = _find_zsh_param_flags_end(expr, outer_double=outer_double)
        if saw_unsafe:
            raise PolicyError("Zsh parameter evaluation flags (e/%/#/~/P/math) cannot be checked safely")
        if flag_end == -1:
            raise PolicyError("Malformed parameter expansion flags")
        body = expr[flag_end + 1 :]
    prefix = ""
    while body and body[0] in {"~", "=", "^", "+", "#", "!"}:
        prefix += body[0]
        body = body[1:]
    if "~" in prefix:
        raise PolicyError("Zsh ~ glob-substitution expansion cannot be checked safely")
    if not body and prefix in {"#", "!"}:
        return
    if not prefix and body in {"?", "$", "-"}:
        return
    if body.startswith(("${", '"', "'")):
        raise PolicyError("Nested or quoted parameter expansion cannot be checked safely")
    match = PARAM_VAR_PREFIX_RE.match(body)
    if not match:
        raise PolicyError("Unsupported parameter expansion syntax cannot be checked safely")
    var, subscript, rest = match.group(1), match.group(2), match.group(3)
    if subscript is not None and not SAFE_SUBSCRIPT_RE.fullmatch(subscript):
        raise PolicyError("Dynamic array subscript inside parameter expansion cannot be checked safely")
    rest = _validate_param_subscript_chain(rest)
    if "!" in prefix:
        is_safe_keys = subscript in {"@", "*"} and rest == ""
        is_safe_prefix_list = subscript is None and rest in {"@", "*"}
        if not (is_safe_keys or is_safe_prefix_list):
            raise PolicyError("Indirect parameter expansion ${!var} cannot be checked safely")
        return
    assign_op = PARAM_ASSIGN_OP_RE.match(rest)
    if assign_op:
        if var[0].isalpha() or var[0] == "_":
            target_env.add(var)
            _validate_int_var_assignment(var, rest[assign_op.end() :], "parameter assignment")
        return
    if not rest:
        return
    if rest.startswith(":"):
        if not rest.startswith((":-", ":+", ":?", ":=", "::=")) and not SAFE_SLICE_RE.fullmatch(rest):
            raise PolicyError("Dynamic parameter slice or modifier cannot be checked safely")
        return
    if rest[0] not in {"-", "+", "?", "#", "%", "/", "^", ","}:
        raise PolicyError("Unsupported parameter expansion operator cannot be checked safely")


def _check_unbraced_dollar(raw, start_idx):
    """Reject unbraced zsh `$~var` / `$^~var` glob-substitution and non-integer `$var[expr]` / `$$[expr]` subscripts."""
    n = len(raw)
    if start_idx >= n:
        return 0
    if raw[start_idx] in {"$", "?", "#", "-", "!", "@", "*"} and start_idx + 1 < n and raw[start_idx + 1] == "[":
        _validate_param_subscript_chain(raw[start_idx + 1 :])
        return 1 if raw[start_idx] == "$" else 0
    j = start_idx
    saw_tilde = False
    while j < n and raw[j] in {"~", "=", "^", "+", "#"}:
        if raw[j] == "~":
            saw_tilde = True
        j += 1
    if saw_tilde and j < n and (raw[j].isalnum() or raw[j] in {"_", "@", "*", "{", "("}):
        raise PolicyError("Zsh ~ glob-substitution expansion cannot be checked safely")
    match = UNBRACED_SUB_RE.match(raw[j:])
    if match:
        _validate_param_subscript_chain(raw[j + match.end() :])
    return 1 if raw[start_idx] == "$" else 0


def _collect_param_assignments(raw, target_env, nested_scripts, outer_double=False):
    """Inspect every `${...}`, `$...`, and nested `$(...)`/`` `...` ``/`$((...))` outside single quotes."""
    if "$" not in raw and "`" not in raw:
        return
    in_single = False
    in_double = False
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if in_single:
            if ch == "'":
                in_single = False
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == '"':
            in_double = not in_double
            i += 1
            continue
        if not outer_double and not in_double and ch == "$" and i + 1 < n and raw[i + 1] == "'":
            close = _skip_ansi_c_quote(raw, i)
            if close >= n:
                raise PolicyError("Unterminated ANSI-C quotation")
            i = close + 1
            continue
        if not outer_double and not in_double and ch == "'":
            in_single = True
            i += 1
            continue
        if ch == "$" and i + 1 < n:
            if raw[i + 1 : i + 3] == "((":
                raise PolicyError("Arithmetic expansion inside parameter expansion cannot be checked safely")
            if raw[i + 1] == "[":
                raise PolicyError("Arithmetic substitution inside parameter expansion cannot be checked safely")
            if raw[i + 1] == "(":
                end = _find_matching_paren(raw, i + 1)
                if end >= n:
                    raise PolicyError("Unterminated command substitution inside parameter expansion")
                nested_scripts.append(raw[i + 2 : end])
                i = end + 1
                continue
            if raw[i + 1] == "{":
                effective_double = outer_double or in_double
                close = _find_matching_brace(raw, i + 1, outer_double=effective_double)
                if close >= n:
                    raise PolicyError("Unterminated parameter expansion")
                inner = raw[i + 2 : close]
                _record_param_expr_assignment(inner, target_env, outer_double=effective_double)
                _collect_param_assignments(inner, target_env, nested_scripts, outer_double=effective_double)
                i = close + 1
                continue
            i += _check_unbraced_dollar(raw, i + 1)
        elif ch == "`":
            end = _find_closing_backtick(raw, i)
            if end >= n:
                raise PolicyError("Unterminated backtick substitution inside parameter expansion")
            body = raw[i + 1 : end]
            in_dq = outer_double or in_double
            plain = _unescape_backtick_body(body, in_double=False)
            nested_scripts.append(plain)
            if in_dq and '\\"' in body:
                dq_unescaped = _unescape_backtick_body(body, in_double=True)
                if dq_unescaped != plain:
                    nested_scripts.append(dq_unescaped)
            i = end + 1
            continue
        i += 1


def _collect_read_env(tokens, script_env, shell=None):
    """Collect variable names assigned by bash/zsh/ksh `read` (handling attached values, numeric flags, ksh `-p`, and `VAR?prompt`)."""
    i = 1
    while i < len(tokens):
        tok = tokens[i]
        word = tok[0]
        if word == "--":
            for var_tok in tokens[i + 1 :]:
                _record_assigned_var(var_tok, script_env)
            return
        if word.startswith("-") and len(word) > 1 and not word.startswith("--"):
            if _is_control_expansion(tok):
                script_env.add(ENV_EXEC_WILDCARD)
            chars = word[1:]
            step = 1
            for pos, ch in enumerate(chars):
                rem = chars[pos + 1 :]
                if ch in {"a", "A"}:
                    if rem:
                        lhs = rem.split("?", 1)[0]
                        _validate_var_target(lhs, _is_control_expansion(tok), "read")
                        script_env.add(lhs.split("[", 1)[0])
                    elif i + 1 < len(tokens) and not tokens[i + 1][0].startswith("-"):
                        _record_assigned_var(tokens[i + 1], script_env, "read")
                        step = 2
                    break
                if ch in {"t", "k", "n", "N", "u"}:
                    if not rem and i + 1 < len(tokens) and NUMERIC_RE.fullmatch(tokens[i + 1][0]):
                        step = 2
                    break
                if ch == "p":
                    if not rem and shell != "ksh":
                        step = 2
                    break
                if ch in {"d", "i"}:
                    if not rem:
                        step = 2
                    break
            i += step
            continue
        _record_assigned_var(tok, script_env)
        i += 1


def _collect_print_env(exe, tokens, script_env):
    """Collect variable names assigned by `printf -v` or zsh `print -v`, failing closed on dynamic leading flags."""
    val_chars = {"f", "u", "C", "x", "X"} if exe == "print" else set()
    i = 1
    while i < len(tokens) and tokens[i][0].startswith("-"):
        tok = tokens[i]
        word = tok[0]
        if word in {"--", "-"}:
            return
        if _is_control_expansion(tok):
            script_env.add(ENV_EXEC_WILDCARD)
            return
        if word.startswith("--"):
            i += 1
            continue
        chars = word[1:]
        step = 1
        for pos, ch in enumerate(chars):
            rem = chars[pos + 1 :]
            if ch == "v":
                if rem:
                    _validate_var_target(rem, _is_control_expansion(tok), exe)
                    script_env.add(rem.split("[", 1)[0])
                elif i + 1 < len(tokens):
                    _record_assigned_var(tokens[i + 1], script_env, exe)
                    step = 2
                break
            if ch in val_chars:
                if not rem:
                    step = 2
                break
        i += step
    if i < len(tokens) and _is_control_expansion(tokens[i]) and (exe == "print" or i + 1 < len(tokens)):
        script_env.add(ENV_EXEC_WILDCARD)


def _collect_var_builtin_env(exe, tokens, script_env):
    """Collect variable names assigned by `mapfile`, `readarray`, or `getopts`."""
    if exe == "getopts":
        if len(tokens) > 1 and _is_control_expansion(tokens[1]):
            script_env.add(ENV_EXEC_WILDCARD)
            return
        idx = 2 if len(tokens) > 1 and tokens[1][0] == "--" else 1
        if idx + 1 < len(tokens):
            _record_assigned_var(tokens[idx + 1], script_env)
        return
    value_opts = {"-d", "-n", "-O", "-s", "-u", "-C", "-c"}
    i = 1
    while i < len(tokens):
        tok = tokens[i]
        word = tok[0]
        if word == "--":
            i += 1
            break
        if word.startswith("-") and _is_control_expansion(tok):
            script_env.add(ENV_EXEC_WILDCARD)
        if word in value_opts:
            i += 2
            continue
        if word.startswith("-"):
            i += 1
            continue
        _record_assigned_var(tok, script_env)
        i += 1
    for tok in tokens[i:]:
        _record_assigned_var(tok, script_env)


def _collect_set_env(tokens, script_env):
    """Collect zsh `set -A` array targets and shell export options from `set`."""
    for idx in range(1, len(tokens)):
        word = tokens[idx][0]
        if word == "--":
            break
        if word in {"-A", "+A"} and idx + 1 < len(tokens):
            _record_assigned_var(tokens[idx + 1], script_env, "set -A")
        elif word.startswith(("-", "+")) and not word.startswith(("--", "++")) and "A" in word[1:]:
            pos = word.find("A", 1)
            rem = word[pos + 1 :]
            if rem:
                _validate_var_target(rem, _is_control_expansion(tokens[idx]), "set -A")
                script_env.add(rem.split("[", 1)[0])
            elif idx + 1 < len(tokens):
                _record_assigned_var(tokens[idx + 1], script_env, "set -A")


def _collect_script_env(tokens, script_env, shell=None):
    """Collect variable names affected by shell option/export/assignment builtins (`set`, `read`, `printf -v`, `print -v`, etc.)."""
    exe = Path(tokens[0][0]).name
    if exe in {"set", "setopt", "emulate"}:
        if exe == "set":
            _collect_set_env(tokens, script_env)
        if any(
            _enables_export_opt(t[0])
            or (t[0].startswith("-") and not t[0].startswith("--") and any(ch in "ak" for ch in t[0][1:]))
            or _is_control_expansion(t)
            for t in tokens[1:]
        ):
            script_env.add(ENV_EXEC_WILDCARD)
        return
    if exe == "unsetopt":
        if any(
            _enables_export_opt(t[0])
            or (t[0].startswith("+") and not t[0].startswith("++") and any(ch in "ak" for ch in t[0][1:]))
            or _is_control_expansion(t)
            for t in tokens[1:]
        ):
            script_env.add(ENV_EXEC_WILDCARD)
        return
    if exe == "shopt":
        if any(
            _enables_export_opt(t[0])
            or (t[0].startswith("-") and not t[0].startswith("--") and "o" in t[0][1:])
            or _is_control_expansion(t)
            for t in tokens[1:]
        ):
            script_env.add(ENV_EXEC_WILDCARD)
        return
    if exe in {"export", "declare", "typeset", "readonly", "local"}:
        for tok in tokens[1:]:
            word = tok[0]
            if word.startswith("-"):
                if _is_control_expansion(tok):
                    script_env.add(ENV_EXEC_WILDCARD)
                continue
            if SHELL_ASSIGNMENT.match(word):
                script_env.add(word.split("=", 1)[0].rstrip("+"))
            elif _is_control_expansion(tok):
                script_env.add(ENV_EXEC_WILDCARD)
            else:
                script_env.add(word)
        return
    if exe == "read":
        _collect_read_env(tokens, script_env, shell=shell)
        return
    if exe in {"printf", "print"}:
        _collect_print_env(exe, tokens, script_env)
        return
    if exe in {"mapfile", "readarray", "getopts"}:
        _collect_var_builtin_env(exe, tokens, script_env)
        return
    if exe == "unset":
        for tok in tokens[1:]:
            if _is_control_expansion(tok):
                raise PolicyError("Dynamic unset option or target cannot be checked safely")
            if tok[0].startswith("-"):
                continue
            _validate_var_target(tok[0], False, "unset", allow_int_var=True)
            script_env.add(tok[0].split("[", 1)[0])


def commands(text, depth=0, shell=None):
    if depth > 8:
        raise PolicyError("Shell nesting exceeds the supported limit")
    text, nodes = parse_shell(text)
    raw = []
    standalone_env = set()
    nested_scripts = []

    def visit(node):
        if node.kind == "commandsubstitution" and text[node.pos[0]] == "`":
            # bashlex parses backtick bodies without POSIX unescaping (`\$`, `\\`, `\"`); check unescaped forms too.
            body = text[node.pos[0] + 1 : node.pos[1] - 1]
            if "\\" in body:
                plain = _unescape_backtick_body(body, in_double=False)
                if plain != body:
                    nested_scripts.append(plain)
                if '\\"' in body:
                    dq_unescaped = _unescape_backtick_body(body, in_double=True)
                    if dq_unescaped not in {body, plain}:
                        nested_scripts.append(dq_unescaped)
        elif node.kind == "word":
            _collect_param_assignments(
                _strip_line_continuations(_mask_command_substitutions(text, node)),
                standalone_env,
                nested_scripts,
            )
        elif node.kind == "for":
            for part in node.parts:
                if part.kind == "word":
                    var_tok = _decode_token(text[part.pos[0] : part.pos[1]], part)
                    _validate_var_target(var_tok[0], _is_control_expansion(var_tok), "for")
                    standalone_env.add(var_tok[0])
                    break
        elif node.kind == "command":
            tokens = []
            prefix_env = set()
            for part in node.parts:
                if part.kind == "word":
                    tokens.append(_decode_token(text[part.pos[0] : part.pos[1]], part))
                elif part.kind == "assignment":
                    masked_assign = _strip_line_continuations(_mask_command_substitutions(text, part))
                    _collect_param_assignments(masked_assign, standalone_env, nested_scripts)
                    assign = _strip_line_continuations(text[part.pos[0] : part.pos[1]])
                    var_name, rhs_raw = assign.split("=", 1)
                    var_name = var_name.rstrip("+")
                    _validate_int_var_assignment(var_name, rhs_raw, "assignment")
                    prefix_env.add(var_name)
            if tokens:
                raw.append((tokens, prefix_env))
            else:
                standalone_env.update(prefix_env)
        for value in vars(node).values():
            for child in (value if isinstance(value, list) else [value]):
                if isinstance(child, bashlex.ast.node):
                    visit(child)

    for node in nodes:
        visit(node)
    expanded = []
    script_env = set()
    for raw_tokens, prefix_env in raw:
        expanded.extend(_expand_parsed_command(raw_tokens, depth, prefix_env, script_env, shell=shell))
    for script in nested_scripts:
        expanded.extend(commands(script, depth + 1, shell=shell))
    if standalone_env or script_env:
        _check_env_overrides(expanded, standalone_env | script_env)
    return expanded


def run(check):
    payload = json.load(sys.stdin)
    try:
        result = check(payload)
    except (PolicyError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        event_name = payload.get("hook_event_name")
        if event_name == "UserPromptSubmit":
            print(f"Merge authorization was not recorded: {error}", file=sys.stderr)
            sys.exit(2)
        if event_name == "PostToolUse":
            result = {
                "hookSpecificOutput": {
                    "hookEventName": "PostToolUse",
                    "additionalContext": f"Post-edit hook failed: {error}",
                }
            }
        else:
            result = deny(f"Hook 无法安全判断此次操作：{error}。请使用明确命令，并继续其他不受阻塞的任务。")
    print(json.dumps(result, ensure_ascii=False))
