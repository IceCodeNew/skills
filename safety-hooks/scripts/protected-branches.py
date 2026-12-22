"""Protect shared branch writes through pushes and authorized PR merges."""

import fcntl
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import bashlex
from _hook_common import (
    PolicyError,
    commands,
    deny,
    gh_api_method,
    gh_graphql_high_risk,
    gh_pr_subcommand,
    parse_shell,
    reject_nested_high_risk,
    run,
    shell_texts,
)


def gh_json(args, cwd):
    try:
        result = subprocess.run(
            ["gh", *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=8,
            check=True,
        )
        return json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise PolicyError(
            "GitHub metadata is unavailable; use an explicit repository and PR"
        ) from error


def repository(cwd):
    data = gh_json(["repo", "view", "--json", "nameWithOwner,url"], cwd)
    return urlparse(data["url"]).hostname, data["nameWithOwner"]


def option(words, names, default=None):
    for i, word in enumerate(words):
        for name in names:
            if word == name:
                if i + 1 >= len(words):
                    raise PolicyError(f"Missing {name} value")
                default = words[i + 1]
            elif word.startswith(name + "="):
                default = word.split("=", 1)[1]
            elif len(name) == 2 and word.startswith(name) and len(word) > 2:
                default = word[2:]
    return default


def merge_target(words, cwd):
    executable = Path(words[0]).name
    if executable in {"curl", "wget"} and re.search(
        r"/pulls/\d+/merge|mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest",
        " ".join(words),
    ):
        raise PolicyError(
            "Use gh pr merge with an explicit PR instead of raw HTTP merge requests"
        )
    if executable != "gh":
        return None
    args = words[1:]
    subcommand = gh_pr_subcommand(words)
    if subcommand is not None and subcommand[0] == "merge":
        if "--disable-auto" in args and "--auto" not in args:
            return None
        selected_repo = option(args, {"-R", "--repo"}, os.environ.get("GH_REPO"))
        host = os.environ.get("GH_HOST", "github.com")
        selector = None
        skip = False
        for value in args[subcommand[1] :]:
            if skip:
                skip = False
                continue
            if value in {
                "-R",
                "--repo",
                "--match-head-commit",
                "-t",
                "--subject",
                "-b",
                "--body",
                "-F",
                "--body-file",
                "-A",
                "--author-email",
            }:
                skip = True
            elif not value.startswith("-") and selector is None:
                selector = value
        if selector and selector.startswith("https://"):
            parsed = urlparse(selector)
            match = re.fullmatch(r"/([^/]+/[^/]+)/pull/(\d+)/?", parsed.path)
            if not match:
                raise PolicyError("Unsupported PR URL")
            return parsed.hostname, match[1], int(match[2])
        if selected_repo:
            bits = selected_repo.split("/")
            if len(bits) == 3:
                host, selected_repo = bits[0], "/".join(bits[1:])
            elif len(bits) != 2:
                raise PolicyError("Use owner/repo for the target repository")
        else:
            host, selected_repo = repository(cwd)
        if not selector or not selector.isdecimal():
            data = gh_json(
                [
                    "pr",
                    "view",
                    *([selector] if selector else []),
                    "-R",
                    f"{host}/{selected_repo}",
                    "--json",
                    "number",
                ],
                cwd,
            )
            selector = str(data["number"])
        return host, selected_repo, int(selector)
    if args[:1] == ["api"]:
        endpoint = next(
            (
                value
                for value in args[1:]
                if value == "graphql"
                or value.startswith(("repos/", "/repos/", "https://"))
            ),
            "",
        )
        if endpoint.startswith("https://"):
            parsed = urlparse(endpoint)
            if parsed.hostname != "api.github.com":
                raise PolicyError(
                    "Use an explicit gh API hostname and repository endpoint"
                )
            endpoint = parsed.path
        if endpoint == "graphql":
            if gh_graphql_high_risk(args):
                raise PolicyError(
                    "Use an explicit gh pr merge <number> -R owner/repo; opaque GraphQL merges are blocked"
                )
            return None
        match = re.fullmatch(r"/?repos/([^/]+/[^/]+)/pulls/(\d+)/merge", endpoint)
        if match:
            if gh_api_method(args) in {"GET", "HEAD"}:
                return None
            return (
                option(args, {"--hostname"}, os.environ.get("GH_HOST", "github.com")),
                match[1],
                int(match[2]),
            )
    return None


def state_file(payload):
    session = payload.get("session_id")
    if not isinstance(session, str) or not session:
        raise PolicyError("Missing session identity")
    directory = (
        Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
        / "claude-safety"
    )
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    return directory / (hashlib.sha256(session.encode()).hexdigest() + ".json")


def state(payload, change=None):
    path = state_file(payload)
    with path.with_suffix(".lock").open("a") as lock:
        os.chmod(lock.name, 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = json.loads(path.read_text()) if path.exists() else []
        if not isinstance(data, list):
            raise PolicyError("Invalid merge authorization state")
        if change is not None:
            change(data)
            with tempfile.NamedTemporaryFile(
                mode="w", dir=path.parent, delete=False
            ) as temp:
                json.dump(data, temp)
            os.replace(temp.name, path)
        return data


def record(payload):
    if payload.get("source") not in {None, "user", "sdk"}:
        return {}
    prompt = payload.get("prompt", "")
    match = re.fullmatch(r"(允许|撤销)合并 PR #([1-9][0-9]*)\n?", prompt)
    if payload.get("agent_id") or payload.get("origin", {}).get("kind") not in {
        None,
        "human",
    }:
        return {}
    if prompt == "撤销所有合并授权":
        state(payload, lambda data: data.clear())
    elif match and match[1] == "撤销":
        # Revocation must work even when GitHub or repository discovery is unavailable.
        state(
            payload,
            lambda data: data.__setitem__(
                slice(None),
                [key for key in data if not key.endswith(f"#{int(match[2])}")],
            ),
        )
    elif match:
        host, repo = repository(payload["cwd"])
        key = f"{host}/{repo}#{int(match[2])}".lower()

        def change(data):
            if key in data:
                data.remove(key)
            if match[1] == "允许":
                data.append(key)

        state(payload, change)
    return {}


def check_merge(payload, parsed):
    if payload.get("permission_mode") not in {"bypassPermissions", None}:
        return {}
    tool = payload.get("tool_name", "")
    values = payload.get("tool_input", {})
    cwd = payload["cwd"]
    targets = []
    if tool.endswith("__merge_pull_request"):
        targets.append(
            (
                "github.com",
                f"{values['owner']}/{values['repo']}",
                int(values["pullNumber"]),
            )
        )
    else:
        for text, entries in parsed:
            if re.search(r"\bgh\b.*\b(?:merge|api)\b", text) and re.search(
                r"\b(?:GH_REPO|GH_HOST)=", text
            ):
                raise PolicyError(
                    "Run merge commands without inline GitHub environment changes"
                )
            cmd_targets = [
                target for words in entries if (target := merge_target(words, cwd))
            ]
            if cmd_targets and (
                re.search(r"\b(?:GH_REPO|GH_HOST)=", text)
                or any(
                    Path(words[0]).name in {"cd", "pushd", "export"}
                    for words in entries
                )
                or any(
                    words[:2] == ["gh", "pr"] and "edit" in words for words in entries
                )
            ):
                raise PolicyError(
                    "Run the merge as a separate explicit command without context changes"
                )
            targets.extend(cmd_targets)
    for host, repo, number in targets:
        metadata = gh_json(
            ["api", "--hostname", host, f"repos/{repo}/pulls/{number}"], cwd
        )
        base = metadata["base"]
        if (
            base["repo"]["full_name"].lower() != repo.lower()
            or metadata["number"] != number
        ):
            raise PolicyError("GitHub returned a different PR identity")
        if protected_branch(
            host, repo, base["ref"], base["repo"]["default_branch"], cwd
        ):
            key = f"{host}/{repo}#{number}".lower()
            if key not in state(payload):
                return deny(
                    f"合并 PR #{number} 到受保护分支尚未获授权。请用普通消息申请用户回复「允许合并 PR #{number}」，不要使用阻塞式 AskUserQuestion；继续完成不依赖此次合并的其他任务，不要重试或绕过合并限制。"
                )
    return {}


def protected_branch(host, repo, branch, default, cwd):
    patterns = json.loads(
        Path(__file__).with_name("protected-branches.json").read_text()
    )
    if branch == default or any(
        fnmatch.fnmatchcase(branch.lower(), pattern) for pattern in patterns
    ):
        return True
    pages = gh_json(
        [
            "api",
            "--hostname",
            host,
            f"repos/{repo}/branches?protected=true&per_page=100",
            "--paginate",
            "--slurp",
        ],
        cwd,
    )
    return any(item["name"] == branch for page in pages for item in page)


def shell_expansion(value):
    return any(char in value for char in "$`*?[]{}~")


def git_subcommand(words):
    """Return the literal Git subcommand and its index, if one is visible."""
    index = 1
    value_options = {"-c", "--config-env", "--exec-path", "--git-dir", "--work-tree"}
    while index < len(words):
        word = words[index]
        if word == "--":
            index += 1
            break
        if word == "-C":
            index += 2
            continue
        if word.startswith("-C") and len(word) > 2:
            index += 1
            continue
        if word in value_options:
            index += 2
            continue
        if any(word.startswith(option + "=") for option in value_options):
            index += 1
            continue
        if word.startswith("-"):
            index += 1
            continue
        return word, index
    if index < len(words):
        return words[index], index
    return None, None


def changed_git_context(text):
    """Reject wrappers that can make Git inspect a repository other than payload cwd."""
    _, nodes = parse_shell(text)
    for node in nodes:
        stack = [node]
        while stack:
            current = stack.pop()
            if current.kind == "command":
                parts = [
                    part.word
                    for part in current.parts
                    if part.kind in {"word", "assignment"}
                ]
                for index, word in enumerate(parts):
                    if Path(word).name != "git":
                        continue
                    subcommand, _ = git_subcommand(parts[index:])
                    if subcommand != "push":
                        continue
                    prefix = parts[:index]
                    if any(Path(value).name == "env" for value in prefix):
                        return True
                    if any(
                        re.match(r"^GIT_[A-Za-z0-9_]*=", value)
                        for value in prefix
                    ):
                        return True
            for value in vars(current).values():
                if isinstance(value, bashlex.ast.node):
                    stack.append(value)
                elif isinstance(value, list):
                    stack.extend(
                        child
                        for child in value
                        if isinstance(child, bashlex.ast.node)
                    )
    return False


def check_push(words, cwd, text):
    if Path(words[0]).name != "git":
        return
    subcommand, index = git_subcommand(words)
    if subcommand is None:
        return
    if shell_expansion(subcommand):
        raise PolicyError("Use a literal Git subcommand without shell expansions")
    if subcommand != "push":
        if any(
            words[position : position + 2] == ["-C", "push"]
            for position in range(len(words) - 1)
        ):
            raise PolicyError("Missing git -C directory before the Git subcommand")
        return
    if changed_git_context(text):
        raise PolicyError(
            "Do not change Git repository context with GIT_* assignments or env wrappers"
        )
    if any(shell_expansion(value) for value in (text, *words[1:])):
        raise PolicyError("Use a literal git command without shell expansions")
    if index is None:
        raise PolicyError("Use a literal git subcommand")
    if index != 1:
        # commands() unwraps shell wrappers. Direct -C is supported, but all other
        # Git global options would make the effective repository context ambiguous.
        _, nodes = parse_shell(text)
        if (
            len(nodes) != 1
            or nodes[0].kind != "command"
            or any(part.kind != "word" or part.parts for part in nodes[0].parts)
            or Path(nodes[0].parts[0].word).name != "git"
        ):
            raise PolicyError(
                "Use a separate literal git -C command without shell context changes"
            )
        cursor = 1
        while cursor < len(words) and words[cursor].startswith("-C"):
            directory = words[cursor][2:]
            if words[cursor] == "-C":
                cursor += 1
                if cursor == len(words):
                    raise PolicyError("Missing git -C directory")
                directory = words[cursor]
            if directory:
                # Resolve each chdir separately: relative paths follow the previous
                # -C, symlink/.. uses the physical directory, and -C '' is a no-op.
                cwd = (Path(cwd) / directory).resolve(strict=True)
                if not cwd.is_dir():
                    raise PolicyError("git -C requires a directory")
            cursor += 1
        if cursor == len(words) or words[cursor] != "push":
            raise PolicyError(
                "Only literal git -C directory options are supported before push"
            )
    args = words[index + 1 :]
    if any(arg in {"--all", "--branches", "--mirror"} for arg in args):
        raise PolicyError("明确指定 push 目标分支，避免批量写入受保护分支。")
    positional = []
    skip = False
    for arg in args:
        if skip:
            skip = False
        elif arg in {"--repo", "--receive-pack", "--exec", "-o", "--push-option"}:
            skip = True
        elif not arg.startswith("-"):
            positional.append(arg)
    remote = positional[0] if positional else "origin"
    urls = (
        subprocess.check_output(
            ["git", "remote", "get-url", "--push", "--all", remote], cwd=cwd, text=True
        ).splitlines()
        if ":" not in remote and "/" not in remote
        else [remote]
    )
    destinations = []
    for url in urls:
        if url.startswith("git@"):
            host, repo = url[4:].split(":", 1)
        else:
            parsed = urlparse(url)
            host, repo = parsed.hostname, parsed.path.lstrip("/")
        repo = repo.removesuffix(".git")
        if not host or len(repo.split("/")) != 2:
            raise PolicyError("Cannot resolve the push destination repository")
        metadata = gh_json(["api", "--hostname", host, f"repos/{repo}"], cwd)
        destinations.append((host, repo, metadata["default_branch"]))
    refs = positional[1:]
    if not refs and "--tags" in args:
        return
    if not refs:
        raise PolicyError(
            "明确指定 push 目标分支，避免 Git upstream/refspec 配置改变实际目标。"
        )
    if any(":" not in ref for ref in refs):
        mapping = subprocess.run(
            ["git", "config", "--get-all", f"remote.{remote}.push"],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )
        if mapping.returncode not in {0, 1}:
            raise PolicyError("Cannot read Git push mappings")
        if mapping.stdout.strip():
            raise PolicyError(
                "Use source:refs/heads/destination when the remote has configured push mappings"
            )
    for ref in refs:
        target = ref.lstrip("+").rsplit(":", 1)[-1].removeprefix("refs/heads/")
        if target == "HEAD":
            target = subprocess.check_output(
                ["git", "symbolic-ref", "--short", "HEAD"], cwd=cwd, text=True
            ).strip()
        if not target or any(char in target for char in "*?["):
            raise PolicyError("Use an explicit target branch for git push")
        if any(
            protected_branch(host, repo, target, default, cwd)
            for host, repo, default in destinations
        ):
            raise PolicyError(
                f"禁止直接 push 到受保护分支 {target}；请通过已授权的 PR 合并。"
            )


def reject_composite_push(text, entries):
    """Require a push to be the only literal top-level shell command."""
    if not any(
        Path(words[0]).name == "git" and git_subcommand(words)[0] == "push"
        for words in entries
        if words
    ):
        return
    _, nodes = parse_shell(text)
    if len(nodes) != 1 or nodes[0].kind != "command":
        raise PolicyError(
            "Run git push as one independent literal command without shell composition"
        )
    parts = nodes[0].parts
    if any(part.kind != "word" or part.parts for part in parts):
        raise PolicyError(
            "Run git push as one independent literal command without shell composition"
        )
    words = [part.word for part in parts]
    if not words or Path(words[0]).name != "git":
        raise PolicyError(
            "Run git push as one independent literal command without shell composition"
        )
    if git_subcommand(words)[0] != "push":
        raise PolicyError(
            "Run git push as one independent literal command without shell composition"
        )


def check_push_payload(payload):
    """Apply only the reusable push and protected-branch policy."""
    parsed = []
    for text in shell_texts(payload):
        reject_nested_high_risk(text)
        entries = commands(text)
        reject_composite_push(text, entries)
        parsed.append((text, entries))
    for text, entries in parsed:
        if any(
            Path(words[0]).name == "git" and "push" in words[1:] for words in entries
        ) and any(
            Path(words[0]).name in {"cd", "pushd", "export"} for words in entries
        ):
            raise PolicyError(
                "Run push as a separate command from its target repository"
            )
        for words in entries:
            check_push(words, payload["cwd"], text)
    return parsed


def check_generic(payload):
    """Apply only push and protected-branch checks to non-Claude events."""
    return check_push_payload(payload)


def check(payload):
    if payload.get("hook_event_name") == "UserPromptSubmit":
        return record(payload)
    parsed = check_push_payload(payload)
    return check_merge(payload, parsed)


if __name__ == "__main__":
    run(check)
