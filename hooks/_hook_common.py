"""Shared shell parsing and Claude hook protocol."""

import json
import re
import shlex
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
SHELL_LANGUAGES = {"shell", "sh", "bash", "zsh", "dash", "ksh", "fish"}
SAFE_SCRIPT_LANGUAGES = {"python", "javascript", "typescript"}
POSIX_SHELLS = {"bash", "sh", "dash", "zsh", "ksh"}
XARGS_BLOCKED_TARGETS = {
    "git", "gh", "curl", "wget", "find", *POSIX_SHELLS, "fish",
    "npm", "pnpm", "bun", "yarn", "npx", "bunx", "vite", "uvicorn", "next", "nuxt", "astro", "fastapi",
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
PKG_RUNNERS = {"npm", "pnpm", "bun", "yarn"}
PKG_RUN_SUBCOMMANDS = {"run", "run-", "run-s", "run-sc", "run-scr", "run-scri", "run-scrip", "run-script", "rum", "urn"}
PKG_EXEC_SUBCOMMANDS = {"exec", "exe", "x", "dlx"}
PKG_VALUE_FLAGS = {"--prefix", "-C", "--cwd", "--workspace", "-w", "--dir", "--filter", "-F"}
PKG_BOOL_FLAGS = {
    "-s", "--silent", "-q", "--quiet", "--if-present", "--workspaces", "--ws",
    "-r", "--recursive", "--parallel", "--stream", "--bun", "--watch", "--hot",
    "--smol", "--no-color", "--color",
}
NPX_RUNNERS = {"npx", "bunx"}
NPX_VALUE_FLAGS = {"-p", "--package", "-c", "--call"}
NPX_BOOL_FLAGS = {
    "-y", "--yes", "-s", "--silent", "-q", "--quiet", "--no", "--no-install",
    "--bun", "--offline", "--prefer-offline", "--prefer-online",
}
DIRECT_DEV_SERVERS = {"vite", "next", "nuxt", "astro", "fastapi"}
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


def _decode_token(raw):
    """Decode one bashlex word span into (word, is_dynamic, cleaned_raw)."""
    cleaned = _strip_line_continuations(raw)
    if not cleaned:
        raise PolicyError("Unsupported empty word after line continuation")
    parts = shlex.split(cleaned)
    if not parts:
        raise PolicyError("Unsupported control whitespace in command")
    return parts[0], _has_dynamic_syntax(cleaned), cleaned


ENV_WILDCARD = "*"
ENV_EXEC_WILDCARD = "**"
SHELL_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\+?=")
BLOCKED_SHELL_BUILTINS = {"eval", "source", ".", "fc", "compgen", "complete", "enable", "bind", "sched", "zmodload", "zpty"}
GIT_DANGEROUS_ENV_EXACT = {"GIT_EXTERNAL_DIFF", "GIT_EXEC_PATH", "GIT_SEQUENCE_EDITOR", "GIT_EDITOR", "GIT_ASKPASS"}
NPM_DANGEROUS_ENV = {
    "npm_config_call", "npm_config_script_shell", "npm_config_shell",
    "npm_config_userconfig", "npm_config_globalconfig", "npm_config_editor",
    "npm_config_browser", "npm_config_viewer", "npm_config_onload_script",
}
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
        tokens.pop(0)
    return tokens, changed_dir, False, xargs_replace, env_names


def _unwrap_wrappers(tokens):
    """Strip known wrapper binaries and return (unwrapped_tokens, changed_dir, env_names)."""
    tokens = list(tokens)
    saw_xargs = False
    xargs_replace = None
    changed_dir = False
    env_names = set()
    while tokens and not _is_control_expansion(tokens[0]) and Path(tokens[0][0]).name in WRAPPERS:
        wrapper = Path(tokens.pop(0)[0]).name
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
                if token in {"-o", "+o"} and _norm_shell_opt(tokens[index + 1][0]) in {"allexport", "noallexport", "keyword"}:
                    exports_env = True
            index += 2
            continue
        if token.startswith("--"):
            if _norm_shell_opt(token[2:]) in {"allexport", "noallexport", "keyword"}:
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
                        if ch == "o" and _norm_shell_opt(tokens[index + 1][0]) in {"allexport", "noallexport", "keyword"}:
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
    """Extract shell strings passed to `npx -c`/`--call`, `bunx -c`/`--call`, or `npm exec`/`exe`/`x`."""
    exe = Path(tokens[0][0]).name
    if exe not in NPX_RUNNERS and exe != "npm":
        return []
    sep = next((j for j in range(1, len(tokens)) if tokens[j][0] == "--"), len(tokens))
    head = tokens[1:sep]
    if exe == "npm" and not any(t[0] in {"exec", "exe", "x"} for t in head):
        return []
    value_flags = {"-p", "--package", *PKG_VALUE_FLAGS}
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
        if tok in NPX_BOOL_FLAGS or "=" in tok:
            i += 1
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
    if sub_idx < len(tokens) and tokens[sub_idx][0] == "subtree":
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


def _validate_pkg_leading_options(exe, tokens, start, extra_value_flags=()):
    """Advance past package-runner flags; fail closed if an unknown flag precedes dynamic subcommands."""
    value_flags = PKG_VALUE_FLAGS | set(extra_value_flags)
    i = start
    while i < len(tokens):
        tok = tokens[i]
        word = tok[0]
        if _is_control_expansion(tok):
            raise PolicyError(f"Use literal {exe} options and subcommand")
        if word == "--":
            next_idx = i + 1
            if next_idx < len(tokens) and _is_control_expansion(tokens[next_idx]):
                raise PolicyError(f"Use literal {exe} options and subcommand")
            return next_idx
        if word in value_flags:
            if i + 1 < len(tokens):
                _require_unsplit_value(tokens[i + 1], f"{exe} {word}")
            i += 2
            continue
        if word in PKG_BOOL_FLAGS or word in NPX_BOOL_FLAGS or "=" in word:
            i += 1
            continue
        if word.startswith("-"):
            # Unknown leading flag may be boolean or take one value; check after every matching subcommand and fallback.
            tail = tokens[i + 1 :]
            for idx, item in enumerate(tail):
                if item[0] in PKG_RUN_SUBCOMMANDS | PKG_EXEC_SUBCOMMANDS:
                    _validate_pkg_leading_options(exe, tokens, i + 1 + idx + 1, NPX_VALUE_FLAGS)
            j = i + 1
            if j < len(tokens) and _is_control_expansion(tokens[j]):
                raise PolicyError(f"Use --flag=value before dynamic {exe} subcommands")
            if j < len(tokens) and not tokens[j][0].startswith("-"):
                j += 1
            _validate_pkg_leading_options(exe, tokens, j, extra_value_flags)
            return len(tokens)
        return i
    return i


def _validate_runner_tokens(exe, tokens):
    if exe in PKG_RUNNERS:
        sub_idx = _validate_pkg_leading_options(exe, tokens, 1)
        if sub_idx < len(tokens) and tokens[sub_idx][0] in PKG_RUN_SUBCOMMANDS:
            script_idx = _validate_pkg_leading_options(f"{exe} {tokens[sub_idx][0]}", tokens, sub_idx + 1)
            if script_idx < len(tokens) and _is_control_expansion(tokens[script_idx]):
                raise PolicyError(f"Use a literal {exe} run script name")
        elif sub_idx < len(tokens) and tokens[sub_idx][0] in PKG_EXEC_SUBCOMMANDS:
            _validate_pkg_leading_options(f"{exe} {tokens[sub_idx][0]}", tokens, sub_idx + 1, NPX_VALUE_FLAGS)
    elif exe in NPX_RUNNERS:
        _validate_pkg_leading_options(exe, tokens, 1, NPX_VALUE_FLAGS)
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


def _expand_nested_commands(tokens, depth):
    exe = Path(tokens[0][0]).name
    nested_commands = []
    scripts, exports_env = _extract_shell_c_scripts(tokens)
    for script in scripts:
        nested_commands.extend(commands(script, depth + 1))
    if exe == "find":
        i = 1
        while i < len(tokens):
            tok = tokens[i]
            word = tok[0]
            if word in {"-exec", "-execdir", "-ok", "-okdir"}:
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
    return nested_commands, exports_env


def _check_env_overrides(entries, env_names):
    """Reject inline, wrapper, or exported GIT_* / GH_* / npm_config_* overrides that alter execution or targets."""
    if not env_names:
        return
    has_exec_wildcard = ENV_EXEC_WILDCARD in env_names
    has_wildcard = has_exec_wildcard or ENV_WILDCARD in env_names
    has_git_exec_env = has_exec_wildcard or any(
        name.startswith(("GIT_CONFIG", "GIT_SSH")) or name in GIT_DANGEROUS_ENV_EXACT
        for name in env_names
    )
    has_npm_exec_env = has_exec_wildcard or any(name.lower().replace("-", "_") in NPM_DANGEROUS_ENV for name in env_names)
    has_git_env = has_wildcard or any(name.startswith("GIT_") for name in env_names)
    has_gh_env = has_wildcard or bool(env_names & {"GH_REPO", "GH_HOST"})
    for entry in entries:
        exe = Path(entry[0]).name
        if has_git_exec_env and exe == "git":
            raise PolicyError("Run git without inline config or command-executing environment overrides")
        if has_npm_exec_env and exe in PKG_RUNNERS | NPX_RUNNERS:
            raise PolicyError("Run npm/npx without inline config-call or shell environment overrides")
        if has_git_env and exe == "git" and ("push" in entry[1:] or "subtree" in entry[1:]):
            raise PolicyError("Run git push without inline Git environment overrides")
        if has_gh_env and exe == "gh" and ("merge" in entry[1:] or "api" in entry[1:]):
            raise PolicyError("Run gh merge or api commands without inline GitHub environment overrides")


def _is_blocked_shell_builtin(exe, tokens):
    if exe in BLOCKED_SHELL_BUILTINS:
        return True
    if exe == "trap" and len(tokens) > 1:
        return True
    if exe == "alias" and any("=" in t[0] or _is_control_expansion(t) for t in tokens[1:]):
        return True
    return exe == "hash" and any(
        "=" in t[0] or _is_control_expansion(t) or (t[0].startswith("-") and not t[0].startswith("--") and "p" in t[0][1:])
        for t in tokens[1:]
    )


def _expand_parsed_command(raw_tokens, depth, prefix_env=(), script_env=None):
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
        or _is_blocked_shell_builtin(exe, tokens)
    ):
        raise PolicyError("Dynamic shell execution cannot be checked; use a literal command")
    if script_env is not None:
        _collect_script_env(tokens, script_env)
    _validate_dynamic_control_tokens(tokens)
    nested, nested_exports_env = _expand_nested_commands(tokens, depth)
    if nested_exports_env:
        env_names.add(ENV_EXEC_WILDCARD)
    words = [word for word, _, _ in tokens]
    entries = [*nested, words]
    if changed_dir and any(Path(entry[0]).name in {"git", "gh"} for entry in entries):
        raise PolicyError("Run git or gh directly in the target repository without env -C or sudo -D")
    _check_env_overrides(entries, env_names)
    return entries


def _collect_script_env(tokens, script_env):
    """Collect variable names affected by `set`, `setopt`, `unsetopt`, `shopt`, `emulate`, `export`, `declare`, `typeset`, `readonly`, `local`, or `unset`."""
    exe = Path(tokens[0][0]).name
    if exe in {"set", "setopt", "emulate"}:
        if any(
            _norm_shell_opt(t[0]) in {"allexport", "noallexport", "keyword"}
            or (t[0].startswith("-") and not t[0].startswith("--") and any(ch in "ak" for ch in t[0][1:]))
            or _is_control_expansion(t)
            for t in tokens[1:]
        ):
            script_env.add(ENV_EXEC_WILDCARD)
        return
    if exe == "unsetopt":
        if any(_norm_shell_opt(t[0]) in {"noallexport", "allexport"} or _is_control_expansion(t) for t in tokens[1:]):
            script_env.add(ENV_EXEC_WILDCARD)
        return
    if exe == "shopt":
        if any(
            _norm_shell_opt(t[0]) in {"allexport", "keyword"}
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
    if exe == "unset":
        for tok in tokens[1:]:
            if tok[0].startswith("-"):
                continue
            script_env.add(ENV_WILDCARD if _is_control_expansion(tok) else tok[0])


def commands(text, depth=0):
    if depth > 8:
        raise PolicyError("Shell nesting exceeds the supported limit")
    text, nodes = parse_shell(text)
    raw = []
    standalone_env = set()

    def visit(node):
        if node.kind == "command":
            tokens = []
            prefix_env = set()
            for part in node.parts:
                if part.kind == "word":
                    tokens.append(_decode_token(text[part.pos[0] : part.pos[1]]))
                elif part.kind == "assignment":
                    assign = _strip_line_continuations(text[part.pos[0] : part.pos[1]])
                    prefix_env.add(assign.split("=", 1)[0].rstrip("+"))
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
        expanded.extend(_expand_parsed_command(raw_tokens, depth, prefix_env, script_env))
    if script_env:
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
