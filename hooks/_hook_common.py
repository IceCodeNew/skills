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
ENV_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
HEREDOC_START = re.compile(r"<<(-?)[ \t]*([^ \t\n;&|()<>]+)")
SIMPLE_HEREDOC_DELIM = re.compile(r"""^(?:[A-Za-z_][A-Za-z0-9_-]*|'[A-Za-z_][A-Za-z0-9_-]*'|"[A-Za-z_][A-Za-z0-9_-]*")$""")
# Keep << and <<- separate so tabs cannot prematurely close a non-dash << heredoc,
# and restrict whitespace to space/tab so control characters like `\r` cannot smuggle delimiters in zsh.
HEREDOC_MESSAGE = re.compile(
    r"\$\([ \t]*cat[ \t]+<<[ \t]*(['\"])([A-Za-z_][A-Za-z0-9_-]*)\1[ \t]*\n(?:(?!\2(?:\n|[ \t]*\))).*\n)*\2\n[ \t]*\)"
)
HEREDOC_TAB_MESSAGE = re.compile(
    r"\$\([ \t]*cat[ \t]+<<-[ \t]*(['\"])([A-Za-z_][A-Za-z0-9_-]*)\1[ \t]*\n(?:(?!\t*\2(?:\n|[ \t]*\))).*\n)*\t*\2\n[ \t]*\)"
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
            if match is None:
                # Non-heredoc $(...) opens a nested quoting/case context; fail closed when << is present.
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
            elif ch == "]":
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


def _consume_wrapper_options(wrapper, words):
    """Consume known wrapper options and return (remaining_words, changed_dir, lookup_only, xargs_replace)."""
    value_flags = WRAPPER_VALUE_FLAGS.get(wrapper, set())
    opt_value_flags = WRAPPER_OPT_VALUE_FLAGS.get(wrapper, set())
    bool_flags = WRAPPER_BOOL_FLAGS.get(wrapper, set())
    accepts_env = wrapper in {"env", "sudo"}
    changed_dir = False
    xargs_replace = None
    while words and (words[0].startswith("-") or (accepts_env and ENV_ASSIGNMENT.match(words[0]))):
        flag = words.pop(0)
        if flag == "--":
            break
        if accepts_env and ENV_ASSIGNMENT.match(flag):
            continue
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
            if not words:
                raise PolicyError(f"Missing {wrapper} {flag} value")
            val = words.pop(0)
            if wrapper == "xargs" and flag == "-I":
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
        while words and ENV_ASSIGNMENT.match(words[0]):
            words.pop(0)
    if wrapper == "timeout" and words:
        words.pop(0)
    return words, changed_dir, False, xargs_replace


def _unwrap_wrappers(words):
    """Strip known wrapper binaries and return (unwrapped_words, changed_dir)."""
    words = list(words)
    saw_xargs = False
    xargs_replace = None
    changed_dir = False
    while words and Path(words[0]).name in WRAPPERS:
        wrapper = Path(words.pop(0)).name
        if saw_xargs:
            # xargs can populate a nested wrapper's executable dynamically via stdin or -I.
            raise PolicyError(f"xargs cannot wrap {wrapper}")
        if wrapper == "xargs":
            saw_xargs = True
        words, wrapper_chdir, lookup_only, replace_str = _consume_wrapper_options(wrapper, words)
        changed_dir |= wrapper_chdir
        if replace_str is not None:
            xargs_replace = replace_str
        if lookup_only:
            return [], changed_dir
    if saw_xargs:
        if not words:
            raise PolicyError("xargs target command cannot be dynamic")
        if xargs_replace is not None and (not xargs_replace or xargs_replace in words[0]):
            raise PolicyError("xargs placeholder cannot be used in the target command name")
        if Path(words[0]).name in XARGS_BLOCKED_TARGETS:
            raise PolicyError("xargs cannot supply dynamic arguments to git, gh, find, HTTP clients, dev servers, or shells")
    return words, changed_dir


def _extract_fish_scripts(words):
    scripts = []
    index = 1
    while index < len(words):
        token = words[index]
        if token == "--":
            break
        if token in {"-c", "-C", "--command", "--init-command"}:
            if index + 1 >= len(words):
                raise PolicyError(f"Missing fish {token} command string")
            scripts.append(words[index + 1])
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
                    elif index + 1 < len(words):
                        scripts.append(words[index + 1])
                        index += 1
                    else:
                        raise PolicyError(f"Missing fish -{ch} command string")
                    break
            index += 1
            continue
        break
    return scripts


def _extract_posix_shell_scripts(words):
    index = 1
    has_c = False
    while index < len(words):
        token = words[index]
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
    if index >= len(words):
        raise PolicyError(f"Missing {Path(words[0]).name} -c command string")
    return [words[index]]


def _extract_shell_c_scripts(words):
    exe = Path(words[0]).name
    if exe == "fish":
        return _extract_fish_scripts(words)
    if exe in POSIX_SHELLS:
        return _extract_posix_shell_scripts(words)
    return []


def _expand_nested_commands(words, depth):
    exe = Path(words[0]).name
    nested_commands = []
    for script in _extract_shell_c_scripts(words):
        nested_commands.extend(commands(script, depth + 1))
    if exe == "find":
        for i, word in enumerate(words):
            if word in {"-exec", "-execdir", "-ok", "-okdir"}:
                nested = words[i + 1 :]
                end = next((j for j, tok in enumerate(nested) if tok in {";", "+"}), len(nested))
                nested_commands.extend(commands(shlex.join(nested[:end]), depth + 1))
    return nested_commands


def commands(text, depth=0):
    if depth > 8:
        raise PolicyError("Shell nesting exceeds the supported limit")
    text, nodes = parse_shell(text)
    raw = []

    def visit(node):
        if node.kind == "command":
            words = [shlex.split(text[p.pos[0] : p.pos[1]])[0] for p in node.parts if p.kind == "word"]
            if words:
                raw.append(words)
        for value in vars(node).values():
            for child in (value if isinstance(value, list) else [value]):
                if isinstance(child, bashlex.ast.node):
                    visit(child)

    for node in nodes:
        visit(node)
    expanded = []
    for raw_words in raw:
        words, changed_dir = _unwrap_wrappers(raw_words)
        if not words:
            continue
        exe = Path(words[0]).name
        if "$" in words[0] or "`" in words[0] or exe in {"eval", "source", "."}:
            raise PolicyError("Dynamic shell execution cannot be checked; use a literal command")
        nested = _expand_nested_commands(words, depth)
        if changed_dir and any(Path(entry[0]).name in {"git", "gh"} for entry in (words, *nested)):
            raise PolicyError("Run git or gh directly in the target repository without env -C or sudo -D")
        expanded.extend(nested)
        expanded.append(words)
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
