"""Shared Bash AST parsing, guardrail threat model, and hook protocol.

Guardrail boundary and threat model:
- Purpose: accident-prevention PreToolUse guardrails for cooperative coding agents
  (`block-rm`, `protected-branches`, `require-tmux`).
- In scope: Bash/POSIX shell parsing via `tree-sitter-bash` (failing closed on syntax
  errors and malformed heredoc delimiters), common command wrappers (`sudo`, `env`,
  `xargs`, `timeout`, `exec`, `nice`, `time`, `command`, `builtin`, `nohup`, `setsid`,
  `busybox`, `toybox`), nested shell `-c` scripts, `find -exec` actions, and rejecting
  dynamic command names (`$CMD`, `eval`, `source`, `.`).
- Explicit non-goals (out of scope): acting as an adversarial security sandbox against
  hostile agents, arbitrary scripting runtimes (`python3 -c`, `node -e`), or obscure
  shell-dialect internals. Use OS sandboxes or containers when isolation is required.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

import tree_sitter
import tree_sitter_bash

_BASH_PARSER = tree_sitter.Parser(tree_sitter.Language(tree_sitter_bash.language()))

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
POSIX_SHELLS = {"bash", "sh", "dash", "zsh", "ksh"}
SHELL_VALUE_OPTIONS = {"-o", "+o", "-O", "+O", "--rcfile", "--init-file"}
DYNAMIC_NODES = {"simple_expansion", "expansion", "command_substitution", "process_substitution", "arithmetic_expansion"}
_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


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


def _node_text(node, source):
    return source[node.start_byte : node.end_byte].decode("utf-8", errors="surrogateescape")


def _validate_heredoc(node, source):
    """Fail closed when a heredoc delimiter is missing or does not stand alone on its line."""
    op_node = node.children[0] if node.children else None
    start_node = next((c for c in node.children if c.type == "heredoc_start"), None)
    end_node = next((c for c in node.children if c.type == "heredoc_end"), None)
    if not (op_node and start_node and end_node) or end_node.start_byte == end_node.end_byte:
        raise PolicyError("Unterminated or malformed heredoc")
    op_bytes = source[op_node.start_byte : op_node.end_byte]
    prefix = source[source.rfind(b"\n", 0, end_node.start_byte) + 1 : end_node.start_byte]
    if (op_bytes == b"<<-" and any(b != 9 for b in prefix)) or (op_bytes != b"<<-" and prefix):
        raise PolicyError("Malformed heredoc closing delimiter")
    if end_node.end_byte < len(source) and source[end_node.end_byte] != 10:
        raise PolicyError("Heredoc closing delimiter must end its line")


def _parse_bash(text):
    """Parse Bash source with tree-sitter-bash, failing closed on syntax or heredoc errors."""
    source = text.encode("utf-8", errors="surrogateescape")
    root = _BASH_PARSER.parse(source).root_node
    if root.has_error:
        raise PolicyError("Unsupported or malformed shell syntax")

    def walk(node):
        if node.type == "heredoc_redirect":
            _validate_heredoc(node, source)
        for child in node.children:
            walk(child)

    walk(root)
    return source, root


def _decode_word(node, source):
    """Decode one tree-sitter-bash word node into `(text, has_dynamic_expansion)`."""
    kind, raw = node.type, _node_text(node, source)
    if kind in {"command_name", "string", "concatenation"}:
        children = node.children if kind == "concatenation" else [c for c in node.children if c.is_named]
        chunks, dynamic = [], False
        for child in children:
            if child.type == "comment":
                continue
            part, is_dyn = _decode_word(child, source) if child.is_named else (_node_text(child, source), False)
            chunks.append(part)
            dynamic |= is_dyn
        return "".join(chunks), dynamic
    if kind == "raw_string":
        return raw[1:-1], False
    if kind == "string_content":
        return re.sub(r'\\([\n$`"\\])', lambda m: "" if m[1] == "\n" else m[1], raw), False
    if kind == "word":
        return re.sub(r"\\([\s\S])", lambda m: "" if m[1] == "\n" else m[1], raw), False
    if kind in DYNAMIC_NODES:
        return raw, True
    if kind == "translated_string":
        inner = next((c for c in node.children if c.type == "string"), None)
        return _decode_word(inner, source) if inner is not None else (raw, False)
    return raw, False


def _trailing_redirect_args(cmd_node):
    """Collect command arguments that tree-sitter-bash attaches to sibling redirect nodes."""
    parent = cmd_node.parent
    if not parent or parent.type != "redirected_statement" or parent.child_by_field_name("body") != cmd_node:
        return []
    extra = []
    for child in parent.children:
        if child.type == "file_redirect":
            extra.extend(child.children_by_field_name("destination")[1:])
        elif child.type == "heredoc_redirect":
            extra.extend(child.children_by_field_name("argument"))
            for sub in child.children:
                if sub.type == "file_redirect":
                    extra.extend(sub.children_by_field_name("destination")[1:])
    return sorted(extra, key=lambda node: node.start_byte)


def is_single_literal_command(text, exe_name):
    """Return True if `text` is one bare literal command invoking `exe_name` without redirects or assignments."""
    source, root = _parse_bash(text)
    stmts = [c for c in root.children if c.is_named and c.type != "comment"]
    if len(stmts) != 1 or stmts[0].type != "command":
        return False
    cmd = stmts[0]
    if any(c.type in {"variable_assignment", "file_redirect", "heredoc_redirect", "herestring_redirect"} for c in cmd.children):
        return False
    names = cmd.children_by_field_name("name")
    if len(names) != 1 or names[0].start_byte == names[0].end_byte:
        return False
    decoded = [_decode_word(n, source) for n in [names[0], *cmd.children_by_field_name("argument")]]
    return Path(decoded[0][0]).name == exe_name and not any(dynamic for _, dynamic in decoded)


def _extract_shell_c_script(words):
    """Return the inline script passed to `sh`/`bash`/`dash`/`zsh`/`ksh -c`, or None."""
    i, has_c = 1, False
    while i < len(words):
        tok = words[i]
        if tok in {"--", "-"}:
            i += 1
            break
        if tok in SHELL_VALUE_OPTIONS:
            i += 2
        elif tok.startswith("--"):
            i += 1
        elif tok.startswith("-") and len(tok) > 1:
            has_c |= "c" in tok[1:]
            i += 1
        else:
            break
    return words[i] if has_c and i < len(words) else None


def _expand_command(words, depth):
    if depth > 8:
        raise PolicyError("Shell nesting exceeds the supported limit")
    words = list(words)
    while words and Path(words[0]).name in WRAPPERS:
        wrapper = Path(words.pop(0)).name
        while words and (words[0].startswith("-") or _ASSIGNMENT.match(words[0])):
            flag = words.pop(0)
            if flag == "--":
                break
            if wrapper == "env" and (flag.startswith("--split-string") or (flag.startswith("-") and not flag.startswith("--") and "S" in flag[1:])):
                raise PolicyError("Use a literal command instead of env --split-string")
            if wrapper == "command" and re.fullmatch(r"-p?[vV]|-[vV]p", flag):
                return []
            if flag in WRAPPER_VALUE_FLAGS.get(wrapper, ()) and words:
                words.pop(0)
        if wrapper == "timeout" and words:
            words.pop(0)
    if not words:
        return []
    exe = Path(words[0]).name
    if "$" in words[0] or "`" in words[0] or exe in {"eval", "source", "."}:
        raise PolicyError("Dynamic shell execution cannot be checked; use a literal command")
    expanded = []
    if exe in POSIX_SHELLS and (script := _extract_shell_c_script(words)) is not None:
        expanded.extend(commands(script, depth + 1))
    if exe == "find":
        i = 1
        while i < len(words):
            if words[i] in {"-exec", "-execdir", "-ok", "-okdir"}:
                end = next((j for j in range(i + 1, len(words)) if words[j] in {";", "+"}), len(words))
                expanded.extend(_expand_command(words[i + 1 : end], depth + 1))
                i = end + 1
            else:
                i += 1
    expanded.append(words)
    return expanded


def commands(text, depth=0):
    if depth > 8:
        raise PolicyError("Shell nesting exceeds the supported limit")
    source, root = _parse_bash(text)
    raw = []

    def visit(node):
        if node.type == "command":
            names = node.children_by_field_name("name")
            if names and names[0].start_byte < names[0].end_byte:
                nodes = [names[0], *node.children_by_field_name("argument"), *_trailing_redirect_args(node)]
                raw.append([_decode_word(w, source)[0] for w in nodes])
        for child in node.children:
            visit(child)

    visit(root)
    return [entry for words in raw for entry in _expand_command(words, depth)]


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
