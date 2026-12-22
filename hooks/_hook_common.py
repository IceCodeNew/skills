"""Shared shell parsing and Claude hook protocol."""

import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

import bashlex

WRAPPER_VALUE_FLAGS = {
    "sudo": {
        "-u",
        "-g",
        "-h",
        "-p",
        "--user",
        "--group",
        "--host",
        "--prompt",
    },
    "env": {"-u", "-C", "--unset", "--chdir"},
    "xargs": {
        "-n",
        "-P",
        "-I",
        "-d",
        "-s",
        "--max-args",
        "--max-procs",
        "--replace",
        "--delimiter",
    },
    "timeout": {"-s", "-k", "--signal", "--kill-after"},
    "exec": {"-a"},
    "nice": {"-n", "--adjustment"},
    "time": {"-o", "-f", "--output", "--format"},
}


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
    tool = payload.get("tool_name", "")
    values = payload.get("tool_input") or {}
    if not tool or tool == "Bash":
        command = values.get("command", "")
        if not isinstance(command, str):
            raise PolicyError("Bash command must be a string")
        return [command]
    if tool.endswith("__merge_pull_request"):
        return []
    if tool.endswith(("__ctx_execute", "__ctx_execute_file")):
        language = values.get("language")
        code = values.get("code")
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
            if isinstance(item, str):
                extracted.append(item)
            elif isinstance(item, dict) and isinstance(item.get("command"), str):
                extracted.append(item["command"])
            else:
                raise PolicyError(
                    "ctx_batch requires literal shell command strings or objects"
                )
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


def parse_shell(text):
    """Return the source that the AST positions refer to, and its nodes."""
    try:
        return _parse_shell(text)
    except PolicyError:
        raise
    except Exception as error:
        # bashlex reports unsupported syntax through many unrelated exception types.
        raise PolicyError(f"Unsupported shell syntax: {error}") from error


def _parse_shell(text):
    # bashlex cannot parse a quoted heredoc inside a command substitution.
    text = HEREDOC_MESSAGE.sub("$(cat < /dev/null)", text)
    edits = []
    has_command = False
    start = 0
    while start is not None:
        offset, start = start, None
        redirect = None
        heredocs = []
        for token in bashlex.tokenizer.tokenizer(
            text[offset:], bashlex.state.parserstate()
        ):
            kind = token.ttype.name
            begin = offset + token.lexpos
            if kind in {"TIME", "TIMEOPT"}:
                # bashlex cannot parse the time keyword; blanks keep positions valid.
                end = begin + len(token.value)
                edits.append((begin, end, " " * len(token.value)))
            elif kind != "NEWLINE":
                has_command = True
            if redirect:
                heredocs.append((*redirect, offset + token.endlexpos, token.value))
            redirect = (
                (begin, kind) if kind in {"LESS_LESS", "LESS_LESS_MINUS"} else None
            )
            if kind == "NEWLINE" and heredocs:
                # Quotes in a heredoc body are data, so resume scanning after it.
                start = begin + 1
                break
        for begin, kind, end, word in heredocs if start is not None else ():
            delimiter = shlex.split(word)[0]
            tabs = r"\t*" if kind == "LESS_LESS_MINUS" else ""
            close = re.compile(
                rf"^{tabs}{re.escape(delimiter)}(?:\n|\Z)", re.MULTILINE
            ).search(text, start)
            if close is None:
                raise PolicyError("Unterminated heredoc")
            if delimiter != word:
                # bashlex 0.18 does not remove quotes from heredoc delimiters.
                edits.append((begin, end, " < /dev/null"))
                edits.append((start, close.end(), ""))
            start = close.end()
    # bashlex raises on input that holds no command, such as a lone comment.
    if not has_command:
        return text, []
    for begin, end, replacement in sorted(edits, reverse=True):
        text = text[:begin] + replacement + text[end:]
    return text, bashlex.parse(text)


def commands(text, depth=0):
    if depth > 8:
        raise PolicyError("Shell nesting exceeds the supported limit")
    text, nodes = parse_shell(text)
    result = []

    def visit(node):
        if node.kind == "command":
            words = [
                shlex.split(text[part.pos[0] : part.pos[1]])[0]
                for part in node.parts
                if part.kind == "word"
            ]
            if words:
                result.append(words)
        for value in vars(node).values():
            if isinstance(value, bashlex.ast.node):
                visit(value)
            elif isinstance(value, list):
                for child in value:
                    if isinstance(child, bashlex.ast.node):
                        visit(child)

    for node in nodes:
        visit(node)
    expanded = []
    for words in result:
        while words and Path(words[0]).name in {
            "command",
            "builtin",
            "exec",
            "env",
            "sudo",
            "xargs",
            "timeout",
            "nohup",
            "nice",
            "time",
            "setsid",
            "busybox",
            "toybox",
        }:
            wrapper = Path(words.pop(0)).name
            while words and (
                words[0].startswith("-")
                or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0])
            ):
                flag = words.pop(0)
                if wrapper == "env" and (
                    flag == "-S" or flag.startswith("--split-string")
                ):
                    raise PolicyError(
                        "Use a literal command instead of env --split-string"
                    )
                if wrapper == "command" and re.fullmatch(r"-p?[vV]", flag):
                    # These options look the name up without running it.
                    words.clear()
                if flag in WRAPPER_VALUE_FLAGS.get(wrapper, ()) and words:
                    words.pop(0)
            if wrapper == "timeout" and words:
                words.pop(0)
        if not words:
            continue
        executable = Path(words[0]).name
        if "$" in words[0] or "`" in words[0] or executable in {"eval", "source", "."}:
            raise PolicyError(
                "Dynamic shell execution cannot be checked; use a literal command"
            )
        if executable in {"bash", "sh", "dash", "zsh"}:
            flags = [
                i
                for i, word in enumerate(words[1:], 1)
                if word.startswith("-") and "c" in word
            ]
            if flags and flags[0] + 1 < len(words):
                expanded.extend(commands(words[flags[0] + 1], depth + 1))
        if executable == "find":
            for marker in ("-exec", "-execdir", "-ok", "-okdir"):
                if marker in words:
                    nested = words[words.index(marker) + 1 :]
                    end = next(
                        (i for i, word in enumerate(nested) if word in {";", "+"}),
                        len(nested),
                    )
                    expanded.extend(commands(shlex.join(nested[:end]), depth + 1))
        expanded.append(words)
    return expanded


def run(check):
    payload = json.load(sys.stdin)
    try:
        result = check(payload)
    except (
        PolicyError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
    ) as error:
        if payload.get("hook_event_name") == "UserPromptSubmit":
            print(f"Merge authorization was not recorded: {error}", file=sys.stderr)
            sys.exit(2)
        result = deny(
            f"Hook 无法安全判断此次操作：{error}。请使用明确命令，并继续其他不受阻塞的任务。"
        )
    print(json.dumps(result, ensure_ascii=False))
