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
    "xargs": {"-n", "-P", "-I", "-L", "-E", "-d", "-s", "-a", "--max-args", "--max-procs", "--replace", "--max-lines", "--eof", "--delimiter", "--arg-file"},
    "timeout": {"-s", "-k", "--signal", "--kill-after"},
    "exec": {"-a"},
    "nice": {"-n", "--adjustment"},
    "time": {"-o", "-f", "--output", "--format"},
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
WRAPPERS = {*WRAPPER_VALUE_FLAGS, "command", "builtin", "nohup", "setsid", "busybox", "toybox"}
SHELL_LANGUAGES = {"shell", "sh", "bash", "zsh", "dash", "ksh", "fish"}
SAFE_SCRIPT_LANGUAGES = {"python", "javascript", "typescript"}
SHELL_VALUE_OPTIONS = {"-o", "+o", "--rcfile", "--init-file"}
# Keep << and <<- separate so tabs cannot prematurely close a non-dash << heredoc.
HEREDOC_MESSAGE = re.compile(
    r"\$\(\s*cat\s+<<\s*(['\"])(\w+)\1[ \t]*\n(?:(?!\2(?:\n|[ \t]*\))).*\n)*\2\n\s*\)"
)
HEREDOC_TAB_MESSAGE = re.compile(
    r"\$\(\s*cat\s+<<-\s*(['\"])(\w+)\1[ \t]*\n(?:(?!\t*\2(?:\n|[ \t]*\))).*\n)*\t*\2\n\s*\)"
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


def parse_shell(text):
    """Return the source that the AST positions refer to, and its nodes."""
    try:
        # bashlex cannot parse a quoted heredoc inside a command substitution.
        text = HEREDOC_MESSAGE.sub("$(cat < /dev/null)", text)
        text = HEREDOC_TAB_MESSAGE.sub("$(cat < /dev/null)", text)
        edits, has_command, start = [], False, 0
        while start is not None:
            offset, start, redirect, heredocs = start, None, None, []
            for token in bashlex.tokenizer.tokenizer(text[offset:], bashlex.state.parserstate()):
                kind, begin = token.ttype.name, offset + token.lexpos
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
                delimiter = shlex.split(word)[0]
                tabs = r"\t*" if kind == "LESS_LESS_MINUS" else ""
                close = re.compile(rf"^{tabs}{re.escape(delimiter)}(?:\n|\Z)", re.MULTILINE).search(text, start)
                if close is None:
                    raise PolicyError("Unterminated heredoc")
                if delimiter != word:
                    # Quoted heredoc bodies are literal text; replace them before parsing.
                    edits.extend([(begin, end, " < /dev/null"), (start, close.end(), "")])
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


def _unwrap_wrappers(words):
    """Strip known wrapper binaries and fail closed on unrecognized wrapper options."""
    words = list(words)
    while words and Path(words[0]).name in WRAPPERS:
        wrapper = Path(words.pop(0)).name
        value_flags = WRAPPER_VALUE_FLAGS.get(wrapper, set())
        bool_flags = WRAPPER_BOOL_FLAGS.get(wrapper, set())
        while words and (words[0].startswith("-") or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0])):
            flag = words.pop(0)
            if flag == "--":
                break
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", flag):
                continue
            if wrapper == "env" and (
                flag.startswith("--split-string")
                or (flag.startswith("-") and not flag.startswith("--") and "S" in flag[1:])
            ):
                raise PolicyError("Use a literal command instead of env --split-string")
            if wrapper == "command" and re.fullmatch(r"-p?[vV]", flag):
                # These options look the name up without running it.
                return []
            if flag in value_flags:
                if not words:
                    raise PolicyError(f"Missing {wrapper} {flag} value")
                words.pop(0)
                continue
            if any(flag.startswith(opt + "=") for opt in value_flags):
                continue
            if flag in bool_flags:
                continue
            if flag.startswith("-") and not flag.startswith("--") and len(flag) > 2:
                short_head = flag[:2]
                if short_head in value_flags:
                    continue
                if all(f"-{ch}" in bool_flags for ch in flag[1:]):
                    continue
            raise PolicyError(f"Unsupported {wrapper} option: {flag}")
        if wrapper == "timeout" and words:
            words.pop(0)
    return words


def _extract_shell_c_script(words):
    """Return the script passed to `shell -c`, stopping option scanning at the first operand."""
    index = 1
    has_c = False
    while index < len(words):
        token = words[index]
        if token == "--":
            index += 1
            break
        if token in SHELL_VALUE_OPTIONS:
            index += 2
            continue
        if token.startswith("--"):
            index += 1
            continue
        if token.startswith("-") and len(token) > 1:
            if "c" in token[1:]:
                has_c = True
            index += 1
            continue
        if token.startswith("+") and len(token) > 1:
            index += 1
            continue
        break
    if not has_c:
        return None
    if index >= len(words):
        raise PolicyError(f"Missing {Path(words[0]).name} -c command string")
    return words[index]


def _expand_nested_commands(words, depth):
    exe = Path(words[0]).name
    nested_commands = []
    if exe in {"bash", "sh", "dash", "zsh", "ksh", "fish"}:
        script = _extract_shell_c_script(words)
        if script is not None:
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
        words = _unwrap_wrappers(raw_words)
        if not words:
            continue
        exe = Path(words[0]).name
        if "$" in words[0] or "`" in words[0] or exe in {"eval", "source", "."}:
            raise PolicyError("Dynamic shell execution cannot be checked; use a literal command")
        expanded.extend(_expand_nested_commands(words, depth))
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
