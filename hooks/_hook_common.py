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
SHELL_LANGS, SAFE_LANGS = {"shell", "sh", "bash", "zsh", "dash", "ksh", "fish"}, {"python", "javascript", "typescript"}
# Closing parenthesis must follow the first delimiter so commands cannot hide after it.
HEREDOC_MSG = re.compile(r"\$\(\s*cat\s+<<-?\s*(['\"])(\w+)\1[ \t]*\n(?:(?!\t*\2(?:\n|[ \t]*\))).*\n)*\t*\2\n\s*\)")


class PolicyError(Exception):
    pass


def shell_texts(payload):
    tool, vals = payload.get("tool_name", ""), payload.get("tool_input") or {}
    if not tool or tool == "Bash":
        if not isinstance(cmd := vals.get("command", ""), str):
            raise PolicyError("Bash command must be a string")
        return [cmd]
    if tool.endswith("__merge_pull_request"):
        return []
    if tool.endswith(("__ctx_execute", "__ctx_execute_file")):
        lang, code = vals.get("language"), vals.get("code")
        if not isinstance(lang, str) or not isinstance(code, str):
            raise PolicyError("ctx_execute requires literal language and code")
        if (norm := lang.strip().lower()) in SHELL_LANGS:
            return [code]
        if norm in SAFE_LANGS:
            return []
        raise PolicyError(f"Unsupported ctx_execute language: {lang}")
    if tool.endswith(("__ctx_batch", "__ctx_batch_execute")):
        if not isinstance(batch := vals.get("commands"), list):
            raise PolicyError("ctx_batch requires a list of literal shell commands")
        out = []
        for item in batch:
            cmd = item if isinstance(item, str) else item.get("command") if isinstance(item, dict) else None
            if not isinstance(cmd, str):
                raise PolicyError("ctx_batch requires literal shell command strings or objects")
            out.append(cmd)
        return out
    raise PolicyError(f"Unsupported tool for shell safety check: {tool}")


def deny(reason):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}


def parse_shell(text):
    try:
        # bashlex cannot parse quoted heredocs inside $(...) or the `time` keyword.
        text, edits, has_cmd, start = HEREDOC_MSG.sub("$(cat < /dev/null)", text), [], False, 0
        while start is not None:
            off, start, redir, hdocs = start, None, None, []
            for tok in bashlex.tokenizer.tokenizer(text[off:], bashlex.state.parserstate()):
                kind, beg = tok.ttype.name, off + tok.lexpos
                if kind in {"TIME", "TIMEOPT"}:
                    edits.append((beg, beg + len(tok.value), " " * len(tok.value)))
                elif kind != "NEWLINE":
                    has_cmd = True
                if redir:
                    hdocs.append((*redir, off + tok.endlexpos, tok.value))
                redir = (beg, kind) if kind in {"LESS_LESS", "LESS_LESS_MINUS"} else None
                if kind == "NEWLINE" and hdocs:
                    start = beg + 1
                    break
            for beg, kind, end, word in hdocs if start is not None else ():
                delim = shlex.split(word)[0]
                tabs = r"\t*" if kind == "LESS_LESS_MINUS" else ""
                if (close := re.compile(rf"^{tabs}{re.escape(delim)}(?:\n|\Z)", re.MULTILINE).search(text, start)) is None:
                    raise PolicyError("Unterminated heredoc")
                if delim != word:
                    # bashlex 0.18 leaves quotes on heredoc delimiters.
                    edits.extend([(beg, end, " < /dev/null"), (start, close.end(), "")])
                start = close.end()
        if not has_cmd:
            return text, []
        for beg, end, rep in sorted(edits, reverse=True):
            text = text[:beg] + rep + text[end:]
        return text, bashlex.parse(text)
    except PolicyError:
        raise
    except Exception as err:
        raise PolicyError(f"Unsupported shell syntax: {err}") from err


def commands(text, depth=0):
    if depth > 8:
        raise PolicyError("Shell nesting exceeds the supported limit")
    text, nodes = parse_shell(text)
    raw = []

    def visit(node):
        if node.kind == "command" and (ws := [shlex.split(text[p.pos[0] : p.pos[1]])[0] for p in node.parts if p.kind == "word"]):
            raw.append(ws)
        for v in vars(node).values():
            for child in (v if isinstance(v, list) else [v]):
                if isinstance(child, bashlex.ast.node):
                    visit(child)

    for n in nodes:
        visit(n)
    out = []
    for ws in raw:
        while ws and Path(ws[0]).name in WRAPPERS:
            w = Path(ws.pop(0)).name
            while ws and (ws[0].startswith("-") or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", ws[0])):
                flag = ws.pop(0)
                if w == "env" and (flag == "-S" or flag.startswith("--split-string")):
                    raise PolicyError("Use a literal command instead of env --split-string")
                if w == "command" and re.fullmatch(r"-p?[vV]", flag):
                    ws.clear()
                if flag in WRAPPER_VALUE_FLAGS.get(w, ()) and ws:
                    ws.pop(0)
            if w == "timeout" and ws:
                ws.pop(0)
        if not ws:
            continue
        exe = Path(ws[0]).name
        if "$" in ws[0] or "`" in ws[0] or exe in {"eval", "source", "."}:
            raise PolicyError("Dynamic shell execution cannot be checked; use a literal command")
        if exe in {"bash", "sh", "dash", "zsh"}:
            idx = next((i for i, w in enumerate(ws[1:], 1) if w.startswith("-") and not w.startswith("--") and "c" in w[1:]), None)
            if idx and idx + 1 < len(ws):
                out.extend(commands(ws[idx + 1], depth + 1))
        if exe == "find":
            for i, w in enumerate(ws):
                if w in {"-exec", "-execdir", "-ok", "-okdir"}:
                    nested = ws[i + 1 :]
                    end = next((j for j, t in enumerate(nested) if t in {";", "+"}), len(nested))
                    out.extend(commands(shlex.join(nested[:end]), depth + 1))
        out.append(ws)
    return out


def run(check):
    payload = json.load(sys.stdin)
    try:
        res = check(payload)
    except (PolicyError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as err:
        if payload.get("hook_event_name") == "UserPromptSubmit":
            print(f"Merge authorization was not recorded: {err}", file=sys.stderr)
            sys.exit(2)
        res = deny(f"Hook 无法安全判断此次操作：{err}。请使用明确命令，并继续其他不受阻塞的任务。")
    print(json.dumps(res, ensure_ascii=False))
