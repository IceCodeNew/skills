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
    "sudo": {"-n", "-i", "-E", "-H", "-P", "-S", "-A", "-b", "-k", "-K", "-l", "-s", "-v", "--non-interactive", "--login", "--preserve-env", "--set-home"},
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
WRAPPERS = {*WRAPPER_VALUE_FLAGS, "command", "builtin", "nohup", "setsid", "busybox", "toybox"}
SHELL_LANGUAGES = {"shell", "sh", "bash", "zsh", "dash", "ksh", "fish"}
SAFE_SCRIPT_LANGUAGES = {"python", "javascript", "typescript"}
POSIX_SHELLS = {"bash", "sh", "dash", "zsh", "ksh"}
XARGS_BLOCKED_TARGETS = {
    "git", "gh", "curl", "wget", "find", *POSIX_SHELLS, "fish",
    "npm", "pnpm", "bun", "yarn", "npx", "bunx", "vite", "uvicorn", "next", "nuxt", "astro", "fastapi",
}
SHELL_VALUE_OPTIONS = {"-o", "+o", "-O", "+O", "--rcfile", "--init-file"}
FISH_VALUE_OPTIONS = {"-f", "--features", "-d", "--debug", "-o", "--debug-output", "-p", "--profile", "--profile-startup"}
GIT_GLOBAL_VALUE_OPTS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env"}
FIND_VALUE_PREDICATES = {
    "-name", "-iname", "-path", "-ipath", "-wholename", "-iwholename", "-regex", "-iregex",
    "-maxdepth", "-mindepth", "-type", "-size", "-mtime", "-mmin", "-ctime", "-atime",
    "-newer", "-perm", "-user", "-group",
}
PKG_RUNNERS = {"npm", "pnpm", "bun", "yarn"}
NPX_RUNNERS = {"npx", "bunx"}
DIRECT_DEV_SERVERS = {"vite", "next", "nuxt", "astro", "fastapi"}
ENV_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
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
    raw_depth = 0
    for ch in body:
        if ch == "(":
            raw_depth += 1
        elif ch == ")":
            raw_depth -= 1
            if raw_depth < 0:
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


def _consume_wrapper_options(wrapper, tokens):
    """Consume known wrapper options and return (remaining_tokens, changed_dir, lookup_only, xargs_replace)."""
    value_flags = WRAPPER_VALUE_FLAGS.get(wrapper, set())
    opt_value_flags = WRAPPER_OPT_VALUE_FLAGS.get(wrapper, set())
    bool_flags = WRAPPER_BOOL_FLAGS.get(wrapper, set())
    accepts_env = wrapper in {"env", "sudo"}
    changed_dir = False
    xargs_replace = None
    while tokens and (tokens[0][0].startswith("-") or (accepts_env and ENV_ASSIGNMENT.match(tokens[0][0]))):
        flag, is_dynamic, raw = tokens.pop(0)
        if flag == "--":
            break
        if accepts_env and ENV_ASSIGNMENT.match(flag):
            if _has_dynamic_syntax(raw.split("=", 1)[0]):
                raise PolicyError(f"Use literal environment names with {wrapper}")
            continue
        if is_dynamic:
            raise PolicyError(f"Use literal {wrapper} options")
        if wrapper == "env" and (
            flag.startswith("--split-string")
            or (flag.startswith("-") and not flag.startswith("--") and "S" in flag[1:])
        ):
            raise PolicyError("Use a literal command instead of env --split-string")
        if wrapper == "command" and re.fullmatch(r"-p?[vV]", flag):
            # These options look the name up without running it.
            return [], changed_dir, True, xargs_replace
        if _is_chdir_flag(wrapper, flag):
            changed_dir = True
        if flag in value_flags:
            if not tokens:
                raise PolicyError(f"Missing {wrapper} {flag} value")
            val, val_dynamic, _ = tokens.pop(0)
            if wrapper == "xargs" and flag == "-I":
                if val_dynamic:
                    raise PolicyError("Use a literal xargs replace placeholder")
                xargs_replace = val
            continue
        if flag in opt_value_flags or any(opt.startswith("--") and flag.startswith(opt + "=") for opt in (*value_flags, *opt_value_flags)):
            if wrapper == "xargs":
                if flag == "--replace":
                    xargs_replace = "{}"
                elif flag.startswith("--replace="):
                    xargs_replace = flag.split("=", 1)[1]
            continue
        if flag in bool_flags:
            continue
        is_short_cluster = flag.startswith("-") and not flag.startswith("--") and len(flag) > 2
        if is_short_cluster and (flag[:2] in value_flags or all(f"-{ch}" in bool_flags for ch in flag[1:])):
            if wrapper == "xargs" and flag.startswith("-I"):
                xargs_replace = flag[2:]
            continue
        raise PolicyError(f"Unsupported {wrapper} option: {flag}")
    if accepts_env:
        # env and sudo still accept NAME=VALUE assignments after `--`.
        while tokens and ENV_ASSIGNMENT.match(tokens[0][0]):
            if _has_dynamic_syntax(tokens[0][2].split("=", 1)[0]):
                raise PolicyError(f"Use literal environment names with {wrapper}")
            tokens.pop(0)
    if wrapper == "timeout" and tokens:
        if tokens[0][1]:
            raise PolicyError("Use a literal timeout duration")
        tokens.pop(0)
    return tokens, changed_dir, False, xargs_replace


def _unwrap_wrappers(tokens):
    """Strip known wrapper binaries and return (unwrapped_tokens, changed_dir)."""
    tokens = list(tokens)
    saw_xargs = False
    xargs_replace = None
    changed_dir = False
    while tokens and not tokens[0][1] and Path(tokens[0][0]).name in WRAPPERS:
        wrapper = Path(tokens.pop(0)[0]).name
        if saw_xargs:
            # xargs can populate a nested wrapper's executable dynamically via stdin or -I.
            raise PolicyError(f"xargs cannot wrap {wrapper}")
        if wrapper == "xargs":
            saw_xargs = True
        tokens, wrapper_chdir, lookup_only, replace_str = _consume_wrapper_options(wrapper, tokens)
        changed_dir |= wrapper_chdir
        if replace_str is not None:
            xargs_replace = replace_str
        if lookup_only:
            return [], changed_dir
    if saw_xargs:
        if not tokens:
            raise PolicyError("xargs target command cannot be dynamic")
        if xargs_replace is not None and (not xargs_replace or xargs_replace in tokens[0][0]):
            raise PolicyError("xargs placeholder cannot be used in the target command name")
        if Path(tokens[0][0]).name in XARGS_BLOCKED_TARGETS:
            raise PolicyError("xargs cannot supply dynamic arguments to git, gh, find, HTTP clients, dev servers, or shells")
    return tokens, changed_dir


def _extract_fish_scripts(tokens):
    scripts = []
    index = 1
    while index < len(tokens):
        token, is_dynamic, _ = tokens[index]
        if is_dynamic:
            raise PolicyError("Use literal fish options before commands")
        if token == "--":
            break
        if token in {"-c", "-C", "--command", "--init-command"}:
            if index + 1 >= len(tokens):
                raise PolicyError(f"Missing fish {token} command string")
            if tokens[index + 1][1]:
                raise PolicyError(f"Use a literal fish {token} command string")
            scripts.append(tokens[index + 1][0])
            index += 2
            continue
        if token.startswith(("--command=", "--init-command=")):
            scripts.append(token.split("=", 1)[1])
            index += 1
            continue
        if token in FISH_VALUE_OPTIONS:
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
                        if tokens[index + 1][1]:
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


def _extract_posix_shell_scripts(tokens):
    exe = Path(tokens[0][0]).name
    index = 1
    has_c = False
    while index < len(tokens):
        token, is_dynamic, _ = tokens[index]
        if is_dynamic:
            raise PolicyError(f"Use literal {exe} options before commands")
        if token in {"--", "-"}:
            index += 1
            break
        if token in SHELL_VALUE_OPTIONS:
            index += 2
            continue
        if token.startswith("--"):
            index += 1
            continue
        if token.startswith(("-", "+")) and len(token) > 1:
            chars = token[1:]
            for pos, ch in enumerate(chars):
                if ch == "c" and token.startswith("-"):
                    has_c = True
                elif ch in {"o", "O"}:
                    if pos < len(chars) - 1:
                        # Bundled -oc / -Oc varies across bash/sh/zsh; fail closed.
                        raise PolicyError(f"Separate {token} options before shell commands")
                    index += 1
                    break
            index += 1
            continue
        break
    if not has_c:
        return []
    if index >= len(tokens):
        raise PolicyError(f"Missing {exe} -c command string")
    if tokens[index][1]:
        raise PolicyError(f"Use a literal {exe} -c command string")
    return [tokens[index][0]]


def _extract_shell_c_scripts(tokens):
    exe = Path(tokens[0][0]).name
    if exe == "fish":
        return _extract_fish_scripts(tokens)
    if exe in POSIX_SHELLS:
        return _extract_posix_shell_scripts(tokens)
    return []


def _validate_dynamic_control_tokens(tokens):
    """Fail closed when dynamic expansions obscure policy-checked options or subcommands."""
    exe = Path(tokens[0][0]).name
    if exe == "git":
        i = 1
        while i < len(tokens):
            word, is_dynamic, _ = tokens[i]
            if is_dynamic:
                raise PolicyError("Use literal git options and subcommand")
            if word in GIT_GLOBAL_VALUE_OPTS:
                i += 2
                continue
            if word.startswith("-"):
                i += 1
                continue
            if word == "subtree" and i + 1 < len(tokens) and tokens[i + 1][1]:
                raise PolicyError("Use a literal git subtree subcommand")
            break
    elif exe == "gh":
        i = 1
        while i < len(tokens) and tokens[i][0].startswith("-"):
            if tokens[i][1]:
                raise PolicyError("Use literal gh options and subcommand")
            i += 1
        if i < len(tokens):
            sub, is_dynamic, _ = tokens[i]
            if is_dynamic:
                raise PolicyError("Use a literal gh subcommand")
            if sub == "pr":
                j = i + 1
                while j < len(tokens):
                    tok, dyn, _ = tokens[j]
                    if dyn:
                        raise PolicyError("Use literal gh pr options and subcommand")
                    if tok in {"-R", "--repo"}:
                        j += 2
                        continue
                    if tok.startswith("-"):
                        j += 1
                        continue
                    if tok == "merge" and any(d for _, d, _ in tokens[j + 1 :]):
                        raise PolicyError("Use literal arguments with gh pr merge")
                    break
            elif sub == "api":
                rest = tokens[i + 1 :]
                # Allow only a single double-quoted dynamic endpoint GET (no flags or body possible).
                if any(d for _, d, _ in rest) and not (len(rest) == 1 and rest[0][2].startswith('"') and rest[0][2].endswith('"')):
                    raise PolicyError("Use literal options and endpoints with gh api")
    elif exe in PKG_RUNNERS:
        i = 1
        while i < len(tokens) and tokens[i][0].startswith("-"):
            if tokens[i][1]:
                raise PolicyError(f"Use literal {exe} options and subcommand")
            i += 2 if tokens[i][0] in {"--prefix", "-C", "--cwd", "--workspace", "-w"} else 1
        if i < len(tokens):
            if tokens[i][1]:
                raise PolicyError(f"Use a literal {exe} subcommand")
            if tokens[i][0] == "run" and i + 1 < len(tokens) and tokens[i + 1][1]:
                raise PolicyError(f"Use a literal {exe} run script name")
    elif exe in NPX_RUNNERS:
        i = 1
        while i < len(tokens) and tokens[i][0].startswith("-"):
            if tokens[i][1]:
                raise PolicyError(f"Use literal {exe} options and target")
            i += 2 if tokens[i][0] in {"-p", "--package", "-c", "--call"} else 1
        if i < len(tokens) and tokens[i][1]:
            raise PolicyError(f"Use a literal {exe} target")
    elif exe in DIRECT_DEV_SERVERS and len(tokens) > 1 and tokens[1][1]:
        raise PolicyError(f"Use a literal {exe} subcommand")


def _expand_nested_commands(tokens, depth):
    exe = Path(tokens[0][0]).name
    nested_commands = []
    for script in _extract_shell_c_scripts(tokens):
        nested_commands.extend(commands(script, depth + 1))
    if exe == "find":
        i = 1
        while i < len(tokens):
            word, is_dynamic, _ = tokens[i]
            if word in {"-exec", "-execdir", "-ok", "-okdir"}:
                end = next((j for j in range(i + 1, len(tokens)) if tokens[j][0] in {";", "+"}), len(tokens))
                if end == len(tokens):
                    raise PolicyError("Missing find -exec terminator")
                slice_tokens = tokens[i + 1 : end]
                if any(tok[0] in {"-exec", "-execdir", "-ok", "-okdir"} for tok in slice_tokens):
                    raise PolicyError("Use explicit terminators for find -exec")
                dyn_tokens = [tok for tok in slice_tokens if tok[1]]
                if len(dyn_tokens) >= 2 or any(not (tok[2].startswith('"') and tok[2].endswith('"')) for tok in dyn_tokens):
                    raise PolicyError("Use literal arguments inside find -exec")
                nested_commands.extend(_expand_parsed_command(slice_tokens, depth + 1))
                i = end + 1
                continue
            if word in FIND_VALUE_PREDICATES:
                i += 2
                continue
            if is_dynamic:
                raise PolicyError("Use literal find predicates and paths")
            i += 1
    return nested_commands


def _expand_parsed_command(raw_tokens, depth):
    if depth > 8:
        raise PolicyError("Shell nesting exceeds the supported limit")
    tokens, changed_dir = _unwrap_wrappers(raw_tokens)
    if not tokens:
        return []
    exe = Path(tokens[0][0]).name
    if tokens[0][1] or "$" in tokens[0][0] or "`" in tokens[0][0] or exe in {"eval", "source", "."}:
        raise PolicyError("Dynamic shell execution cannot be checked; use a literal command")
    _validate_dynamic_control_tokens(tokens)
    nested = _expand_nested_commands(tokens, depth)
    words = [word for word, _, _ in tokens]
    if changed_dir and any(Path(entry[0]).name in {"git", "gh"} for entry in (words, *nested)):
        raise PolicyError("Run git or gh directly in the target repository without env -C or sudo -D")
    return [*nested, words]


def commands(text, depth=0):
    if depth > 8:
        raise PolicyError("Shell nesting exceeds the supported limit")
    text, nodes = parse_shell(text)
    raw = []

    def visit(node):
        if node.kind == "command":
            tokens = [_decode_token(text[p.pos[0] : p.pos[1]]) for p in node.parts if p.kind == "word"]
            if tokens:
                raw.append(tokens)
        for value in vars(node).values():
            for child in (value if isinstance(value, list) else [value]):
                if isinstance(child, bashlex.ast.node):
                    visit(child)

    for node in nodes:
        visit(node)
    expanded = []
    for raw_tokens in raw:
        expanded.extend(_expand_parsed_command(raw_tokens, depth))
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
