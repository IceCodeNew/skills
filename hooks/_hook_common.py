"""Shared shell parsing and Claude hook protocol."""

import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

import bashlex

WRAPPER_VALUE_FLAGS = {
    "sudo": {"-u", "-g", "-h", "-p", "--user", "--group", "--host", "--prompt"},
    "env": {"-u", "-C", "--unset", "--chdir"},
    "xargs": {"-n", "-P", "-I", "-d", "-s", "--max-args", "--max-procs", "--replace", "--delimiter"},
    "timeout": {"-s", "-k", "--signal", "--kill-after"},
    "exec": {"-a"},
    "nice": {"-n", "--adjustment"},
    "time": {"-o", "-f", "--output", "--format"},
}
WRAPPERS = {*WRAPPER_VALUE_FLAGS, "command", "builtin", "nohup", "setsid", "busybox", "toybox"}
SHELL_LANGUAGES = {"shell", "sh", "bash", "zsh", "dash", "ksh", "fish"}
SAFE_SCRIPT_LANGUAGES = {"python", "javascript", "typescript"}
# The closing parenthesis must follow the first delimiter, or commands could hide.
HEREDOC_MESSAGE = re.compile(
    r"\$\(\s*cat\s+<<-?\s*(['\"])(\w+)\1[ \t]*\n(?:(?!\t*\2(?:\n|[ \t]*\))).*\n)*\t*\2\n\s*\)"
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
                    # Quotes in a heredoc body are data, so resume scanning after it.
                    start = begin + 1
                    break
            for begin, kind, end, word in heredocs if start is not None else ():
                delimiter = shlex.split(word)[0]
                tabs = r"\t*" if kind == "LESS_LESS_MINUS" else ""
                close = re.compile(rf"^{tabs}{re.escape(delimiter)}(?:\n|\Z)", re.MULTILINE).search(text, start)
                if close is None:
                    raise PolicyError("Unterminated heredoc")
                if delimiter != word:
                    # bashlex 0.18 does not remove quotes from heredoc delimiters.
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
    for words in raw:
        while words and Path(words[0]).name in WRAPPERS:
            wrapper = Path(words.pop(0)).name
            while words and (words[0].startswith("-") or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0])):
                flag = words.pop(0)
                if wrapper == "env" and (flag == "-S" or flag.startswith("--split-string")):
                    raise PolicyError("Use a literal command instead of env --split-string")
                if wrapper == "command" and re.fullmatch(r"-p?[vV]", flag):
                    # These options look the name up without running it.
                    words.clear()
                if flag in WRAPPER_VALUE_FLAGS.get(wrapper, ()) and words:
                    words.pop(0)
            if wrapper == "timeout" and words:
                words.pop(0)
        if not words:
            continue
        exe = Path(words[0]).name
        if "$" in words[0] or "`" in words[0] or exe in {"eval", "source", "."}:
            raise PolicyError("Dynamic shell execution cannot be checked; use a literal command")
        if exe in {"bash", "sh", "dash", "zsh"}:
            # Only short flags carry -c; long options like --norc/--rcfile also contain 'c'.
            idx = next((i for i, w in enumerate(words[1:], 1) if w.startswith("-") and not w.startswith("--") and "c" in w[1:]), None)
            if idx and idx + 1 < len(words):
                expanded.extend(commands(words[idx + 1], depth + 1))
        if exe == "find":
            for i, w in enumerate(words):
                if w in {"-exec", "-execdir", "-ok", "-okdir"}:
                    nested = words[i + 1 :]
                    end = next((j for j, tok in enumerate(nested) if tok in {";", "+"}), len(nested))
                    expanded.extend(commands(shlex.join(nested[:end]), depth + 1))
        expanded.append(words)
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
