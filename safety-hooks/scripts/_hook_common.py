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
    "timeout": {"-s", "-k", "--signal", "--kill-after"},
    "exec": {"-a"},
    "nice": {"-n", "--adjustment"},
    "time": {"-o", "--output", "--format"},
    "setsid": set(),
}

COMMAND_WRAPPERS = {
    "command",
    "builtin",
    "exec",
    "env",
    "sudo",
    "timeout",
    "nohup",
    "nice",
    "time",
    "setsid",
}


SHELL_LANGUAGES = {"shell", "sh", "bash", "zsh", "dash", "ksh", "fish"}
SAFE_SCRIPT_LANGUAGES = {"python", "javascript", "typescript"}
SHELL_EXPANSION_CHARS = frozenset("$`<>*?[]{}~")
# Multi-call binaries whose first non-option word is the command they run; unlike a
# plain program, their operands can be a nested command.
MULTI_CALL_BINARIES = {"busybox", "toybox"}
# Tools that run other programs. Their operands may carry a nested command, so they
# are never exempt; only arguments that carry no executable structure stay allowed.
EXECUTING_TOOLS = {
    "docker",
    "podman",
    "make",
    "npm",
    "npx",
    "pnpm",
    "bun",
    "bunx",
    "node",
    "deno",
    "python",
    "python3",
    "uv",
    "cargo",
    "go",
    "mise",
    "just",
    "task",
    "awk",
    "sed",
}
# Programs whose operands are only data. awk and GNU sed can spawn processes
# (`system()`, the `e` command), so they are classified as executing tools instead.
PLAIN_PROGRAMS = {
    "cat",
    "ls",
    "grep",
    "rg",
    "sort",
    "head",
    "tail",
    "wc",
    "diff",
    "echo",
    "printf",
}


# Only the file utilities themselves take script paths as data, not an unknown
# wrapper mentioning cp or mv, or a local executable such as ./cp.
FILE_DATA_PROGRAMS = {"cp", "mv", "/bin/cp", "/bin/mv", "/usr/bin/cp", "/usr/bin/mv"}
TRASH_PROGRAMS = {"/usr/bin/trash", "trash-put", "/usr/bin/trash-put"}
SCRIPT_INTERPRETER = re.compile(r"(?:python|pypy|node|ruby|perl|php|lua)(?:\d+(?:\.\d+)*)?")


class PolicyError(Exception):
    """The operation cannot be checked safely."""


def trash_hint(platform_name=sys.platform):
    """Recommend a command without running it or trusting a tool's PATH."""
    if platform_name == "darwin":
        return "/usr/bin/trash <path>"
    if platform_name.startswith("linux"):
        return "trash-put -- <path>"
    return "系统废纸篓"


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


def _normalize_heredocs(text):
    # bashlex 0.18 does not remove quotes from heredoc delimiters.
    tokens = list(bashlex.tokenizer.tokenizer(text, bashlex.state.parserstate()))
    quoted = []
    for index, token in enumerate(tokens[:-1]):
        if token.ttype.name in {"LESS_LESS", "LESS_LESS_MINUS"}:
            word = tokens[index + 1]
            if word.value.startswith(("'", '"')):
                quoted.append(
                    (token.lexpos, word.endlexpos, shlex.split(word.value)[0])
                )
    for begin, finish, delimiter in reversed(quoted):
        start = text.find("\n", finish)
        end = (
            re.search(
                r"(?m)^\t*" + re.escape(delimiter) + r"(?:\n|$)", text[start + 1 :]
            )
            if start >= 0
            else None
        )
        if end is None:
            raise PolicyError("Unterminated quoted heredoc")
        text = (
            text[:begin]
            + " < /dev/null"
            + text[finish:start]
            + "\n"
            + text[start + 1 + end.end() :]
        )
    return text


def _normalize_reserved_time(text):
    # bashlex 0.18 parses `time` as a reserved node and raises NotImplementedError.
    # Mark command-position time as an ordinary wrapper while preserving its meaning.
    return re.sub(
        r"(?m)(^|[;&|]\s*|\(\s*)time(?=\s|$)",
        r"\1command time",
        text,
    )


def parse_shell(text):
    """Return the exact source indexed by the AST, or a structured policy error."""
    try:
        text = _normalize_heredocs(text)
        try:
            return text, bashlex.parse(text)
        except NotImplementedError:
            normalized = _normalize_reserved_time(text)
            if normalized == text:
                raise
            return normalized, bashlex.parse(normalized)
    except (bashlex.errors.ParsingError, NotImplementedError) as error:
        raise PolicyError(f"Unsupported shell syntax: {error}") from error


def _unwrap_command_words(words):
    """Expand registered command wrappers while preserving unknown wrappers."""
    words = list(words)
    while words:
        # Only the word that becomes the executable is checked here; operands such as
        # `docker run -v "$(pwd)/x"` are data and stay allowed.
        if not words[0] or _has_shell_expansion(words[0]):
            raise PolicyError("Use a literal executable without shell expansions")
        wrapper = Path(words[0]).name
        if wrapper not in COMMAND_WRAPPERS:
            break
        words.pop(0)
        while words and (
            words[0].startswith("-")
            or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0])
        ):
            flag = words.pop(0)
            if flag == "--":
                break
            if wrapper == "env" and flag.startswith(("-S", "--split-string")):
                raise PolicyError("Use a literal command instead of env --split-string")
            if _has_shell_expansion(flag):
                raise PolicyError("Use literal wrapper options and assignments")
            if flag in WRAPPER_VALUE_FLAGS.get(wrapper, ()) and words:
                if _has_shell_expansion(words[0]):
                    raise PolicyError("Use literal wrapper option values")
                words.pop(0)
        if wrapper == "timeout":
            if not words or _has_shell_expansion(words[0]):
                raise PolicyError("Use a literal timeout duration")
            words.pop(0)
    return words


def _has_shell_expansion(value):
    return any(char in value for char in SHELL_EXPANSION_CHARS)


def _command_words(node, text):
    # Keep substitutions intact. shlex alone splits unquoted $(...) at spaces.
    return [
        part.word if part.parts else shlex.split(text[part.pos[0] : part.pos[1]])[0]
        for part in node.parts
        if part.kind == "word"
    ]


def _find_scripts(words):
    for index, word in enumerate(words):
        if word in {"-exec", "-execdir", "-ok", "-okdir"}:
            nested = words[index + 1 :]
            end = next(
                (i for i, arg in enumerate(nested) if arg in {";", "+"}), len(nested)
            )
            yield shlex.join(nested[:end])


def _changes_path(text, nodes):
    """Return whether any command can change PATH, wherever it runs in the text.

    Functions, loops and background jobs can run commands out of source order, so a
    change taints the whole text instead of only the commands written after it.
    """
    for node, _, _ in _shell_commands(nodes):
        words = _command_words(node, text)
        assignments = [part.word for part in node.parts if part.kind == "assignment"]
        # Assignments are ordinary words after export, declare or env.
        if any(value.startswith(("PATH=", "PATH+=")) for value in assignments + words):
            return True
        if {"export", "PATH"} <= set(words):
            return True
    return False


def _applet_words(words):
    """Return the command that a multi-call binary runs, or the words themselves."""
    while len(words) > 1 and Path(words[0]).name in MULTI_CALL_BINARIES:
        applet = _unwrap_command_words(words[1:])
        if not applet:
            break
        words = applet
    return words


def commands(text, depth=0, *, allow_xargs=True, path_changed=False):
    if depth > 8:
        raise PolicyError("Shell nesting exceeds the supported limit")
    text, nodes = parse_shell(text)
    path_changed = path_changed or _changes_path(text, nodes)
    allow_xargs = allow_xargs and not path_changed
    result = []

    for node, _, _ in _shell_commands(nodes):
        words = _command_words(node, text)
        if words:
            result.append((words, any(part.kind == "assignment" for part in node.parts)))
    expanded = []
    for original, assigned in result:
        words = _unwrap_command_words(original)
        if not words:
            continue
        if (
            original[0] in {".", "source", "eval"}
            or (original[0] in {"command", "builtin"} and len(original) > 1 and original[1] in {".", "source", "eval"})
            or words[0] in {".", "source", "eval"}
        ):
            raise PolicyError(
                "Dynamic shell execution cannot be checked; use a literal command"
            )
        applet = _applet_words(words)
        executable = Path(applet[0]).name
        if path_changed and (
            executable in SHELL_LANGUAGES
            or any(Path(word).name in MULTI_CALL_BINARIES for word in words)
        ):
            raise PolicyError(
                "PATH changes cannot be combined with nested shells or multi-call binaries"
            )
        # Only multi-call binaries may precede a bare command; wrappers can change its environment.
        prefix = original[: len(original) - len(applet)]
        bare = allow_xargs and not assigned and all(
            Path(word).name in MULTI_CALL_BINARIES for word in prefix
        )
        if executable == "xargs" and (not bare or _xargs_runs_high_risk(applet)):
            raise PolicyError("Use bare xargs with a literal echo or printf target")
        if executable in {"eval", "source", "."}:
            raise PolicyError(
                "Dynamic shell execution cannot be checked; use a literal command"
            )
        if executable in SHELL_LANGUAGES:
            expanded.extend(commands(_shell_script(applet), depth + 1, allow_xargs=bare))
        if executable == "find":
            for script in _find_scripts(applet):
                expanded.extend(
                    commands(script, depth + 1, allow_xargs=False, path_changed=path_changed)
                )
        expanded.append(words)
    return expanded


HIGH_RISK_EXECUTABLES = {"git", "gh", "curl", "wget"}


def _names_executable(word):
    """Return whether a word names a program that the policy recognizes."""
    executable = Path(word).name
    return (
        word in TRASH_PROGRAMS
        or SCRIPT_INTERPRETER.fullmatch(executable) is not None
        or executable in (
            HIGH_RISK_EXECUTABLES | PLAIN_PROGRAMS | EXECUTING_TOOLS | MULTI_CALL_BINARIES
            | COMMAND_WRAPPERS | SHELL_LANGUAGES | {"rm"}
        )
    )


def _git_subcommand(words):
    """Return the first literal Git subcommand after global options."""
    index = 1
    value_flags = {"-c", "--config-env", "--exec-path", "--git-dir", "--work-tree"}
    while index < len(words):
        word = words[index]
        if word == "-C" or word in value_flags:
            index += 2
            continue
        if word.startswith("-C") and len(word) > 2:
            index += 1
            continue
        if any(word.startswith(flag + "=") for flag in value_flags):
            index += 1
            continue
        if word.startswith("-"):
            index += 1
            continue
        return word
    return None


GH_PR_VALUE_OPTIONS = {"-R", "--repo"}
GH_BOOLEAN_OPTIONS = {"--help", "--version"}


def _gh_option_end(args, index):
    option = args[index]
    if option in GH_PR_VALUE_OPTIONS:
        return index + 2 if index + 1 < len(args) else None
    if option.startswith("--repo=") or (
        option.startswith("-R") and len(option) > 2
    ):
        return index + 1
    if option in GH_BOOLEAN_OPTIONS or any(
        option.startswith(flag + "=") for flag in GH_BOOLEAN_OPTIONS
    ):
        return index + 1
    return None


def gh_pr_subcommand(words):
    """Return gh pr's subcommand and its index after valid option/value pairs."""
    if not words or Path(words[0]).name != "gh":
        return None
    args = words[1:]
    index = 0
    while index < len(args) and args[index] != "pr":
        next_index = _gh_option_end(args, index)
        if next_index is None:
            return None
        index = next_index
    if index == len(args):
        return None
    index += 1
    while index < len(args):
        if args[index] == "--":
            return None
        if not args[index].startswith("-"):
            return args[index], index + 1
        next_index = _gh_option_end(args, index)
        if next_index is None:
            return None
        index = next_index
    return None


def opaque_request_args(executable, args):
    """Request bodies, configuration and URL lists are not visible in argv."""
    if executable == "curl":
        short = ("-d", "-F", "-K", "-T")
        long = {
            "--data", "--data-raw", "--data-binary", "--data-urlencode",
            "--form", "--json", "--config", "--upload-file",
        }
    elif executable == "wget":
        short = ("-i",)
        long = {
            "--input-file", "--post-data", "--post-file", "--body-data",
            "--body-file", "--config",
        }
    else:
        return False
    return any(
        arg.startswith(short) or arg.partition("=")[0] in long
        or arg.startswith("@") or "=@" in arg
        for arg in args
    )


def gh_api_method(args):
    """Resolve gh api's method without letting one flag hide another."""
    method = None
    for index, arg in enumerate(args):
        if arg in {"-X", "--method"}:
            value = args[index + 1] if index + 1 < len(args) else ""
        elif arg.startswith("--method="):
            value = arg.partition("=")[2]
        elif arg.startswith("-X"):
            value = arg[2:].removeprefix("=")
        else:
            continue
        if not value or value.startswith("-"):
            raise PolicyError("Missing gh api method")
        if method is not None and method != value.upper():
            raise PolicyError("Conflicting gh api methods; specify one HTTP method")
        method = value.upper()
    has_body = any(
        arg.startswith(("-f", "-F", "--field", "--raw-field", "--input")) or "@" in arg
        for arg in args
    )
    if has_body and method in {"GET", "HEAD"}:
        raise PolicyError("Use a read method without request data for a merge endpoint")
    return method or ("POST" if has_body else "GET")


def shell_expansion(text):
    """Detect shell syntax whose value cannot be statically inspected."""
    quote = None
    escaped = False
    for char in text:
        if escaped:
            escaped = False
            continue
        if quote == "'":
            if char == "'":
                quote = None
            continue
        if quote == '"':
            if char == '"':
                quote = None
            elif char == "\\":
                escaped = True
            elif char in "$`":
                return True
            continue
        if char in "'\"":
            quote = char
        elif char == "\\":
            escaped = True
        elif char in "$`<>*?[]{}~":
            return True
    return False


def _dynamic_client_argument(word):
    """Return whether a client argument contains unresolved shell syntax."""
    if word.startswith(("query=", "-fquery=", "--data=")) and word.count("{") == word.count("}"):
        # A quoted GraphQL query is a static payload, not brace expansion.
        return any(char in word for char in "$`*?[]~")
    return _has_shell_expansion(word)


def gh_graphql_high_risk(args):
    """Reject opaque GraphQL input and mutations regardless of the calling adapter."""
    return any(
        _dynamic_client_argument(arg)
        or arg.partition("=")[0] == "--input"
        or "@" in arg
        or "mutation" in arg
        or "mergePullRequest" in arg
        or "enablePullRequestAutoMerge" in arg
        or "enqueuePullRequest" in arg
        for arg in args
    )


def _risk_text(value):
    return bool(
        re.search(r"\bgit\b.*\bpush\b", value, re.IGNORECASE | re.DOTALL)
        or re.search(r"\bgh\b.*\bmerge\b", value, re.IGNORECASE | re.DOTALL)
        or re.search(
            r"\b(?:curl|wget)\b.*(?:/merge\b|mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest)",
            value,
            re.IGNORECASE | re.DOTALL,
        )
    )


def _shell_commands(nodes, *, stdin=False, substituted=False):
    """Keep input and substitution context attached through compound commands."""
    for node in nodes:
        parts = getattr(node, "parts", ())
        redirects = getattr(node, "redirects", parts)
        has_input = stdin or any(
            part.kind == "redirect" and part.type.startswith("<") for part in redirects
        )
        if node.kind == "command":
            yield node, has_input, substituted
        if node.kind == "pipeline":
            for index, child in enumerate(parts):
                yield from _shell_commands(
                    [child], stdin=has_input or index > 0, substituted=substituted,
                )
            continue
        for value in vars(node).values():
            children = value if isinstance(value, list) else [value]
            yield from _shell_commands(
                (child for child in children if isinstance(child, bashlex.ast.node)),
                stdin=has_input,
                substituted=substituted or node.kind in {"commandsubstitution", "processsubstitution"},
            )


def _nested_risk(value, *, path_changed=False):
    """Return whether nested shell text is opaque or carries a high-risk write."""
    if any(char in value for char in "$`<>*?[]~"):
        return True
    if ("{" in value or "}" in value) and shell_expansion(value):
        return True
    text, nodes = parse_shell(value)
    if _changes_path(text, nodes):
        return True

    for node, stdin, _ in _shell_commands(nodes):
        words = _command_words(node, text)
        assignments = [part.word for part in node.parts if part.kind == "assignment"]
        # Only a GraphQL client may treat quoted braces as query data.
        if any("{" in arg or "}" in arg for arg in assignments + words):
            effective = _unwrap_command_words(words)
            if (
                path_changed
                or effective[1:3] != ["api", "graphql"]
                or Path(effective[0]).name != "gh"
            ):
                return True
            if stdin or gh_graphql_high_risk(effective[1:]):
                return True
            if not any(
                re.fullmatch(r"(?:-f)?query=\s*(?:query\b[^{]*)?\{.+\}\s*", arg, re.DOTALL)
                for arg in effective[3:]
            ):
                return True
            continue
        if _wrapped_high_risk(words, nested=True, stdin=stdin, path_changed=path_changed):
            return True
    return False


def _shell_script(words):
    """Only a literal short -c option (including -lc and -ec) introduces code."""
    for index, option in enumerate(words[1:], 1):
        if option in {"--norc", "--noprofile"}:
            continue
        # Options that take values or select another source are not inspectable.
        if not re.fullmatch(r"-[abcefhiklmnprtuvxBCEHPT]+", option):
            break
        if "c" in option:
            if index + 1 < len(words):
                script = words[index + 1]
                if not script.startswith(("-", "+")) and "$" not in script and "`" not in script:
                    return script
            break
    raise PolicyError("Shell input must be a literal -c script, not stdin or a file")


def _client_high_risk(words):
    if not words:
        return False
    executable = Path(words[0]).name
    if executable == "git":
        subcommand = _git_subcommand(words)
        return subcommand == "push" or (
            subcommand is not None and any(char in subcommand for char in "$`*?[]{}~")
        )
    if executable == "gh":
        args = words[1:]
        if any(char in value for value in args[:2] for char in "$`*?[]{}~"):
            return True
        subcommand = gh_pr_subcommand(words)
        return (
            (subcommand is not None and subcommand[0] == "merge")
            or args[:1] == ["api"]
        )
    if executable in {"curl", "wget"}:
        return (
            opaque_request_args(executable, words[1:])
            or any(_dynamic_client_argument(word) for word in words[1:])
            or _risk_text(shlex.join(words))
        )
    return False


def _arguments_high_risk(words, *, file_data=False, path_changed=False):
    """Scan operands for nested commands, exempting only literal file paths."""
    multi_call = Path(words[0]).name in MULTI_CALL_BINARIES
    for index, word in enumerate(words[1:], 1):
        if word in {"-", "/dev/stdin"} or word.startswith("/dev/fd/"):
            return True
        if Path(word).suffix.lower() in SCRIPT_SUFFIXES:
            if not file_data or _has_shell_expansion(word):
                return True
            if word.startswith("-") and "--" not in words[:index]:
                return True
            continue
        if word.startswith(("-c", "-e", "-m", "-E")) or word.partition("=")[0] in {
            "--eval", "--command", "--exec", "--module",
        }:
            return True
        if word.startswith("-"):
            continue
        if _has_shell_expansion(word):
            return True
        executable = Path(word).name
        if executable == "xargs" or (executable in SHELL_LANGUAGES and not multi_call):
            return True
        if _names_executable(word):
            return _wrapped_high_risk(words[index:], nested=True, path_changed=path_changed)
        if any(char.isspace() for char in word) and _nested_risk(word, path_changed=path_changed):
            return True
    return False


DEV_SERVER_COMMANDS = {
    ("npm", "run", "dev"),
    ("npm", "test"),
    ("pnpm", "dev"),
    ("npx", "serve"),
    ("bunx", "serve"),
}


SCRIPT_SUFFIXES = {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".sh", ".bash", ".rb", ".pl", ".pm", ".php"}
DOCKER_VOLUME_FLAGS = {"-v", "--volume"}
DOCKER_DATA_VALUE_FLAGS = DOCKER_VOLUME_FLAGS | {"--env-file", "-w", "--workdir"}
DOCKER_ALLOWED_IMAGES = {"alpine", "xxx-user-dimension:local"}
DOCKER_PWD_VOLUME = re.compile(r"\$\(pwd\)(?:/[\w./-]+)?:/[\w./-]+")


def _docker_data_high_risk(value, *, volume=False):
    if _has_shell_expansion(value) and not (volume and DOCKER_PWD_VOLUME.fullmatch(value)):
        return True
    path = Path(value)
    return (
        _risk_text(value)
        or value.partition("=")[0] == "--entrypoint"
        or path.suffix.lower() in SCRIPT_SUFFIXES
        or path.name in HIGH_RISK_EXECUTABLES | COMMAND_WRAPPERS | SHELL_LANGUAGES | {"xargs"}
    )


def _docker_run_high_risk(args):
    """Only options parsed before the image count toward the compatibility form."""
    seen = set()
    args = iter(args)
    for word in args:
        if not word.startswith("-"):
            return (
                "--rm" not in seen
                or not seen.intersection(DOCKER_VOLUME_FLAGS)
                or word not in DOCKER_ALLOWED_IMAGES
                or next(args, None) not in {"deps", "echo"}
                or any(_docker_data_high_risk(arg) for arg in args)
            )
        if word == "--rm":
            seen.add(word)
            continue
        flag, equals, value = word.partition("=")
        if flag not in DOCKER_DATA_VALUE_FLAGS:
            return True
        if not equals:
            value = next(args, None)
        if not value or value.startswith("-"):
            return True
        if _docker_data_high_risk(value, volume=flag in DOCKER_VOLUME_FLAGS):
            return True
        seen.add(flag)
    return True


def _executing_tool_high_risk(words):
    """Return whether a tool that runs other programs carries a nested high-risk command."""
    executable = Path(words[0]).name
    literal = tuple(word for word in words[:4] if not word.startswith("-"))
    if literal in DEV_SERVER_COMMANDS:
        return False
    if executable not in {"docker", "podman"}:
        return True

    args = words[1:]
    if not args:
        return True
    if args[:1] == ["rm"] or args[:2] == ["container", "rm"]:
        return any(_has_shell_expansion(arg) for arg in args)
    return args[0] != "run" or _docker_run_high_risk(args[1:])


def _wrapped_high_risk(words, *, nested=False, stdin=False, file_node=None, path_changed=False):
    """Classify the effective executable, regardless of how it was reached."""
    effective = _unwrap_command_words(words)
    if not effective:
        return False
    executable = Path(effective[0]).name
    wrapped = effective != words
    # A changed PATH can replace any program that a nested command names.
    if path_changed and (
        executable == "xargs"
        or executable in SHELL_LANGUAGES
        or (nested and _names_executable(effective[0]))
    ):
        return True
    if executable in PLAIN_PROGRAMS or effective[0] in TRASH_PROGRAMS:
        return False
    if executable == "xargs":
        return wrapped or _xargs_runs_high_risk(effective)
    if executable in HIGH_RISK_EXECUTABLES:
        return (stdin and executable != "git") or ((wrapped or nested) and _client_high_risk(effective))
    if executable in EXECUTING_TOOLS:
        return _executing_tool_high_risk(effective)
    if stdin:
        return True
    if SCRIPT_INTERPRETER.fullmatch(executable):
        return effective[1:] not in (["--version"], ["--help"])
    if executable in SHELL_LANGUAGES:
        return _nested_risk(_shell_script(effective))
    if nested and executable == "rm":
        return True
    file_data = file_node is not None and effective[0] in FILE_DATA_PROGRAMS
    if file_data:
        # Assignments and redirect targets can contain substitutions outside argv.
        for part in file_node.parts:
            operand = part.output if part.kind == "redirect" else part
            if getattr(operand, "parts", ()):
                return True
    return _arguments_high_risk(effective, file_data=file_data, path_changed=path_changed)


XARGS_VALUE_OPTIONS = {
    "-a", "--arg-file", "-d", "--delimiter", "-E", "-I", "-L",
    "-n", "--max-args", "-P", "--max-procs", "-s", "--max-chars",
}
# GNU xargs accepts optional values only as -iVALUE or --replace=VALUE.
XARGS_OPTIONAL_VALUES = {"-i", "--replace", "-e", "--eof", "-l", "--max-lines"}
XARGS_LONG_FLAGS = {
    "--null", "--open-tty", "--interactive", "--no-run-if-empty", "--verbose", "--exit",
}


def _xargs_target(words):
    """Return xargs's explicit command after consuming its own options."""
    args = iter(words[1:])
    for word in args:
        if word == "--":
            return next(args, None)
        if not word.startswith("-"):
            return word
        if word.startswith("--"):
            if word in XARGS_LONG_FLAGS:
                continue
            option, attached, value = word.partition("=")
        else:
            # In a cluster like -0rI, the first value option owns the rest.
            rest = word[1:].lstrip("0oprtx")
            if not rest and word != "-":
                continue
            option, value = "-" + rest[:1], rest[1:]
            attached = bool(value)
        if option in XARGS_VALUE_OPTIONS:
            if not attached:
                value = next(args, None)
        elif option in XARGS_OPTIONAL_VALUES:
            if not attached:
                continue
        else:
            # Unknown arity or child environment changes (e.g. --process-slot-var).
            return None
        if option in {"-I", "-i", "--replace"} and value == "{}":
            continue
        if not value or _has_shell_expansion(value):
            return None
    return None


def _xargs_runs_high_risk(words):
    """Return whether xargs names anything besides a literal output command."""
    target = _xargs_target(words)
    return words[:1] != ["xargs"] or target not in {"echo", "printf"}


def reject_nested_high_risk(text):
    """Reject opaque nested shells that may carry Git or GitHub writes."""
    text, nodes = parse_shell(text)
    path_changed = _changes_path(text, nodes)

    for node, stdin, substituted in _shell_commands(nodes):
        words = _command_words(node, text)
        if not words:
            continue
        executable = Path(words[0]).name
        if executable in {"gh", "curl", "wget"} and (
            stdin or any(_dynamic_client_argument(word) for word in words[1:])
            or opaque_request_args(executable, words[1:])
            or (words[1:3] == ["api", "graphql"] and shell_expansion(text[node.pos[0] : node.pos[1]]))
        ):
            raise PolicyError(
                "Use literal arguments for Git and GitHub clients; 无法静态确认高风险 GitHub 操作"
            )
        # Conflicting methods are invalid even when Claude's merge gate is inactive.
        if executable == "gh" and words[1:2] == ["api"] and any(
            re.search(r"/pulls/\d+/merge(?:[/?#]|$)", arg) for arg in words[2:]
        ):
            gh_api_method(words[1:])
        if _wrapped_high_risk(
            words,
            stdin=stdin,
            file_node=None if substituted else node,
            path_changed=path_changed,
        ):
            raise PolicyError(
                "Use one explicit command without opaque input or high-risk wrappers"
            )
        if executable == "xargs" and any(part.kind == "assignment" for part in node.parts):
            raise PolicyError(
                "xargs is only allowed as a bare command with a literal echo or printf target"
            )
        if executable == "find" and any(
            _nested_risk(script, path_changed=path_changed) for script in _find_scripts(words)
        ):
            raise PolicyError("Use an explicit command instead of a high-risk find action")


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
            f"Hook 无法安全判断此次操作：{error}。请使用明确命令；删除文件请改用 {trash_hint()}，并继续其他不受阻塞的任务。"
        )
    print(json.dumps(result, ensure_ascii=False))
