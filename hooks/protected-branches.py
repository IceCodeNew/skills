"""Protect shared branch writes through pushes and authorized PR merges."""

import fcntl
import fnmatch
import hashlib
import json
import os
import posixpath
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlparse, urlsplit

from _hook_common import PolicyError, commands, deny, parse_shell, run, shell_texts

MERGE_VALUE_OPTS = {
    "-R", "--repo", "--match-head-commit", "-t", "--subject", "-b", "--body", "-F", "--body-file", "-A", "--author-email",
}
API_VALUE_OPTS = {
    "-X", "--method", "-H", "--header", "-f", "--raw-field", "-F", "--field",
    "--input", "-q", "--jq", "-t", "--template", "--hostname", "--cache", "--preview", "-p",
}
PUSH_VALUE_OPTS = {"--receive-pack", "--exec", "-o", "--push-option", "--repo"}
CONTEXT_COMMANDS = {
    "cd", "pushd", "popd", "chdir", "export", "declare", "typeset",
    "readonly", "local", "set", "setopt", "unsetopt", "shopt", "emulate", "unset",
}
GRAPHQL_MERGE = re.compile(r"\b(mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest)\b")


def _gh_json(args, cwd):
    try:
        res = subprocess.run(["gh", *args], cwd=cwd, capture_output=True, text=True, timeout=8, check=True)
        return json.loads(res.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise PolicyError("GitHub metadata is unavailable; use an explicit repository and PR") from error


def _repository(cwd):
    data = _gh_json(["repo", "view", "--json", "nameWithOwner,url"], cwd)
    return urlparse(data["url"]).hostname, data["nameWithOwner"]


def _parse_options(args, value_opts):
    """Single-pass option parser returning (values, positionals, flags); unpacks short clusters."""
    values: dict[str, list[str]] = {}
    positionals: list[str] = []
    flags: set[str] = set()
    short_value_opts = {opt for opt in value_opts if len(opt) == 2 and opt.startswith("-")}
    index = 0
    while index < len(args):
        token = args[index]
        if token == "--":
            positionals.extend(args[index + 1 :])
            break
        if token in value_opts:
            if index + 1 >= len(args):
                raise PolicyError(f"Missing {token} value")
            flags.add(token)
            values.setdefault(token, []).append(args[index + 1])
            index += 2
            continue
        matched_eq = next((opt for opt in value_opts if token.startswith(opt + "=")), None)
        if matched_eq is not None:
            flags.add(matched_eq)
            values.setdefault(matched_eq, []).append(token.split("=", 1)[1])
            index += 1
            continue
        if token.startswith("-") and not token.startswith("--") and len(token) > 2:
            for pos, ch in enumerate(token[1:]):
                short_opt = f"-{ch}"
                flags.add(short_opt)
                if short_opt in short_value_opts:
                    remainder = token[pos + 2 :]
                    if remainder:
                        values.setdefault(short_opt, []).append(remainder)
                    else:
                        if index + 1 >= len(args):
                            raise PolicyError(f"Missing {short_opt} value")
                        values.setdefault(short_opt, []).append(args[index + 1])
                        index += 1
                    break
            index += 1
            continue
        if token.startswith("-"):
            # Preserve `=value` on non-value flags so `--disable-auto=false` is not treated as `--disable-auto`.
            flags.add(token)
        else:
            positionals.append(token)
        index += 1
    return values, positionals, flags


def _collected(values, names):
    return [val for name in names for val in values.get(name, ())]


def _pr_merge_target(args, cwd):
    opt_map, positionals, flags = _parse_options(args[2:], MERGE_VALUE_OPTS)
    disable_auto = bool(flags & {"--disable-auto", "--disable-auto=true"}) and not any(
        flag.startswith("--disable-auto=") and flag != "--disable-auto=true" for flag in flags
    )
    enable_auto = any(flag == "--auto" or flag.startswith("--auto=") for flag in flags)
    if disable_auto and not enable_auto:
        return None
    repo_values = _collected(opt_map, ("-R", "--repo"))
    if len({repo.lower() for repo in repo_values}) > 1:
        raise PolicyError("Conflicting repository flags; specify one repository")
    selected = repo_values[-1] if repo_values else os.environ.get("GH_REPO")
    host = os.environ.get("GH_HOST") or "github.com"
    selector = positionals[0] if positionals else None
    if selector and selector.startswith("https://"):
        parsed = urlparse(selector)
        match = re.fullmatch(r"/([^/]+/[^/]+)/pull/(\d+)/?", parsed.path)
        if not match:
            raise PolicyError("Unsupported PR URL")
        return parsed.hostname, match[1], int(match[2])
    if selected:
        bits = selected.split("/")
        if len(bits) == 3:
            host, selected = bits[0], "/".join(bits[1:])
        elif len(bits) != 2:
            raise PolicyError("Use owner/repo for the target repository")
    else:
        host, selected = _repository(cwd)
    if not selector or not selector.isdecimal():
        pr_view = ["pr", "view", *([selector] if selector else []), "-R", f"{host}/{selected}", "--json", "number"]
        selector = str(_gh_json(pr_view, cwd)["number"])
    return host, selected, int(selector)


def _api_merge_target(args):
    opt_map, positionals, _ = _parse_options(args[1:], API_VALUE_OPTS)
    endpoint = positionals[0] if positionals else ""
    field_values = _collected(opt_map, ("-f", "-F", "--field", "--raw-field"))
    opaque = bool(opt_map.get("--input")) or any("@" in value for value in field_values)
    if endpoint.startswith("https://"):
        parsed = urlsplit(endpoint)
        if parsed.hostname != "api.github.com":
            raise PolicyError("Use an explicit gh API hostname and repository endpoint")
        raw_path = parsed.path
    else:
        if urlsplit(endpoint).scheme:
            raise PolicyError("Use an explicit gh API hostname and repository endpoint")
        # Strip leading slashes before urlsplit so //repos/... is not parsed as a netloc.
        raw_path = urlsplit(endpoint.lstrip("/")).path
    path = posixpath.normpath("/" + unquote(raw_path)).lstrip("/")
    if path == "graphql":
        if opaque or GRAPHQL_MERGE.search(" ".join(args)):
            raise PolicyError("Use an explicit gh pr merge <number> -R owner/repo; opaque GraphQL merges are blocked")
        return None
    match = re.fullmatch(r"repos/([^/]+/[^/]+)/pulls/(\d+)/merge", path)
    if not match:
        return None
    methods = _collected(opt_map, ("-X", "--method"))
    if not methods:
        methods = ["POST" if opaque or field_values else "GET"]
    if len({method.upper() for method in methods}) > 1:
        raise PolicyError("Conflicting gh api methods; specify one method")
    if methods[0].upper() in {"GET", "HEAD"}:
        return None
    hostnames = opt_map.get("--hostname") or []
    host = hostnames[-1] if hostnames else (os.environ.get("GH_HOST") or "github.com")
    return host, match[1], int(match[2])


def merge_target(words, cwd):
    exe, args = Path(words[0]).name, words[1:]
    if exe in {"curl", "wget"} and re.search(rf"/pulls/\d+/merge|{GRAPHQL_MERGE.pattern}", " ".join(words)):
        raise PolicyError("Use gh pr merge with an explicit PR instead of raw HTTP merge requests")
    if exe != "gh":
        return None
    if args and args[0].startswith("-") and "merge" in args:
        raise PolicyError("Put gh options after pr merge and specify the repository explicitly")
    if args[:1] == ["pr"]:
        # gh also accepts the repository between pr and its subcommand.
        i = 1
        while i < len(args) and args[i].startswith("-"):
            if args[i] in {"-R", "--repo"}:
                i += 2
            elif args[i].startswith(("--repo=", "-R")):
                i += 1
            elif "merge" in args[i:]:
                raise PolicyError("Put gh pr options after merge")
            else:
                i += 1
        args = ["pr", *args[i : i + 1], *args[1:i], *args[i + 1 :]]
    if args[:2] == ["pr", "merge"]:
        return _pr_merge_target(args, cwd)
    if args[:1] == ["api"]:
        return _api_merge_target(args)
    return None


def _state(payload, change=None):
    session = payload.get("session_id")
    if not isinstance(session, str) or not session:
        raise PolicyError("Missing session identity")
    state_root = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local/state"))
    directory = state_root / "claude-safety"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / (hashlib.sha256(session.encode()).hexdigest() + ".json")
    with path.with_suffix(".lock").open("a") as lock:
        os.chmod(lock.name, 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = json.loads(path.read_text()) if path.exists() else []
        if not isinstance(data, list):
            raise PolicyError("Invalid merge authorization state")
        if change is not None:
            change(data)
            with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temp:
                json.dump(data, temp)
            os.replace(temp.name, path)
        return data


def _revoke_pr(number):
    suffix = f"#{number}"

    def apply(data):
        data[:] = [key for key in data if not key.endswith(suffix)]

    return apply


def _grant_pr(key):
    def apply(data):
        if key not in data:
            data.append(key)

    return apply


def _record(payload):
    origin_kind = (payload.get("origin") or {}).get("kind")
    if payload.get("source") not in {None, "user", "sdk"} or payload.get("agent_id") or origin_kind not in {None, "human"}:
        return {}
    prompt = payload.get("prompt", "")
    if re.fullmatch(r"撤销所有合并授权\n?", prompt):
        _state(payload, list.clear)
        return {}
    match = re.fullmatch(r"(允许|撤销)合并 PR #([1-9][0-9]*)\n?", prompt)
    if match and match[1] == "撤销":
        # Revocation must work even when GitHub or repository discovery is unavailable.
        _state(payload, _revoke_pr(int(match[2])))
    elif match:
        host, repo = _repository(payload["cwd"])
        key = f"{host}/{repo}#{int(match[2])}".lower()
        _state(payload, _grant_pr(key))
    return {}


def _protected_branch(host, repo, branch, default, cwd):
    patterns = json.loads(Path(__file__).with_name("protected-branches.json").read_text())
    if branch == default or any(fnmatch.fnmatchcase(branch.lower(), pattern) for pattern in patterns):
        return True
    pages = _gh_json(["api", "--hostname", host, f"repos/{repo}/branches?protected=true&per_page=100", "--paginate", "--slurp"], cwd)
    return any(item["name"] == branch for page in pages for item in page)


def _check_merge(payload, parsed):
    if payload.get("permission_mode") not in {"bypassPermissions", None}:
        return {}
    tool, values, cwd, targets = payload.get("tool_name", ""), payload.get("tool_input", {}), payload["cwd"], []
    if tool.endswith("__merge_pull_request"):
        targets.append(("github.com", f"{values['owner']}/{values['repo']}", int(values["pullNumber"])))
    else:
        for text, entries in parsed:
            has_gh_env = bool(re.search(r"\b(?:GH_REPO|GH_HOST)=", text))
            if has_gh_env and re.search(r"\bgh\b.*\b(?:merge|api)\b", text, re.DOTALL):
                raise PolicyError("Run merge commands without inline GitHub environment changes")
            cmd_targets = [target for words in entries if (target := merge_target(words, cwd))]
            has_context_change = any(
                Path(words[0]).name in CONTEXT_COMMANDS or (words[:2] == ["gh", "pr"] and "edit" in words)
                for words in entries
            )
            if cmd_targets and (has_gh_env or has_context_change):
                raise PolicyError("Run the merge as a separate explicit command without context changes")
            targets.extend(cmd_targets)
    for host, repo, number in targets:
        meta = _gh_json(["api", "--hostname", host, f"repos/{repo}/pulls/{number}"], cwd)
        base = meta["base"]
        if base["repo"]["full_name"].lower() != repo.lower() or meta["number"] != number:
            raise PolicyError("PR identity mismatch")
        if _protected_branch(host, repo, base["ref"], base["repo"]["default_branch"], cwd) and f"{host}/{repo}#{number}".lower() not in _state(payload):
            return deny(
                f"合并 PR #{number} 到受保护分支尚未获授权。"
                f"请用普通消息申请用户回复「允许合并 PR #{number}」，勿用 AskUserQuestion；继续其他不依赖此次合并的任务。"
            )
    return {}


def _is_push(words):
    if Path(words[0]).name != "git" or "push" not in words[1:]:
        return False
    i = 1
    while words[i].startswith("-C"):
        i += 2 if words[i] == "-C" else 1
        if i >= len(words) or "push" not in words[i:]:
            return True
    # Only flag push subcommands or unsupported git options before push, not e.g. `git log --grep push`.
    return words[i] in {"push", "subtree"} or words[i].startswith("-")


def _resolve_push_cwd(words, cwd, text):
    i = 1
    if words[i] == "push":
        return cwd, i
    # A wrapper or assignment can change which repository Git will use.
    nodes = parse_shell(text)[1]
    single_literal_git = (
        len(nodes) == 1
        and nodes[0].kind == "command"
        and all(part.kind == "word" and not part.parts for part in nodes[0].parts)
        and Path(nodes[0].parts[0].word).name == "git"
        and not any(any(ch in word for ch in "$`~*?[]{}") for word in words)
    )
    if not single_literal_git:
        raise PolicyError("Use a separate literal git -C command without shell context changes")
    while i < len(words) and words[i].startswith("-C"):
        directory = words[i][2:]
        if words[i] == "-C":
            i += 1
            if i == len(words):
                raise PolicyError("Missing git -C directory")
            directory = words[i]
        if directory:
            # Resolve each chdir separately: relative paths follow the previous -C, symlink/.. uses the physical directory, and -C '' is a no-op.
            cwd = (Path(cwd) / directory).resolve(strict=True)
            if not cwd.is_dir():
                raise PolicyError("git -C requires a directory")
        i += 1
    if i == len(words) or words[i] != "push":
        raise PolicyError("Only literal git -C directory options are supported before push")
    return cwd, i


def _resolve_push_destinations(remote, cwd):
    if ":" not in remote and "/" not in remote:
        urls = subprocess.check_output(["git", "remote", "get-url", "--push", "--all", remote], cwd=cwd, text=True).splitlines()
    else:
        urls = [remote]
    destinations = []
    for url in urls:
        if url.startswith("git@"):
            host, repo = url[4:].split(":", 1)
        else:
            parsed = urlparse(url)
            host, repo = parsed.hostname, parsed.path.lstrip("/")
            # Entire serves GitHub repositories under /gh/, and only GitHub knows their branches.
            if parsed.scheme == "entire" and repo.startswith("gh/"):
                host, repo = "github.com", repo.removeprefix("gh/")
        repo = repo.removesuffix(".git")
        if not host or len(repo.split("/")) != 2:
            raise PolicyError("Cannot resolve the push destination repository")
        default_branch = _gh_json(["api", "--hostname", host, f"repos/{repo}"], cwd)["default_branch"]
        destinations.append((host, repo, default_branch))
    return destinations


def _extract_target_branch(ref, cwd):
    target = ref.lstrip("+").rsplit(":", 1)[-1]
    if target.startswith("refs/heads/"):
        target = target[len("refs/heads/") :]
    elif target.startswith("heads/"):
        target = target[len("heads/") :]
    if target in {"HEAD", "@"}:
        target = subprocess.check_output(["git", "symbolic-ref", "--short", "HEAD"], cwd=cwd, text=True).strip()
    if not target or any(ch in target for ch in "*?[@^~"):
        raise PolicyError("Use an explicit target branch for git push")
    return target


def _check_push(words, cwd, text):
    cwd, push_index = _resolve_push_cwd(words, cwd, text)
    args = words[push_index + 1 :]
    if any("$" in arg or "`" in arg for arg in args):
        raise PolicyError("Use literal push remotes and refspecs instead of shell expansions")
    _, positional, flags = _parse_options(args, PUSH_VALUE_OPTS)
    if any(flag == opt or flag.startswith(opt + "=") for flag in flags for opt in ("--all", "--branches", "--mirror")):
        raise PolicyError("明确指定 push 目标分支，避免批量写入受保护分支。")
    if "--repo" in flags:
        raise PolicyError("Specify the push remote positionally instead of --repo")
    remote = positional[0] if positional else "origin"
    destinations = _resolve_push_destinations(remote, cwd)
    refs = positional[1:]
    if not refs and "--tags" in flags:
        return
    if not refs:
        raise PolicyError("明确指定 push 目标分支，避免 Git upstream/refspec 配置改变实际目标。")
    if any(":" not in ref for ref in refs):
        mapping = subprocess.run(["git", "config", "--get-all", f"remote.{remote}.push"], cwd=cwd, capture_output=True, text=True, check=False)
        if mapping.returncode not in {0, 1}:
            raise PolicyError("Cannot read Git push mappings")
        if mapping.stdout.strip():
            raise PolicyError("Use source:refs/heads/destination when the remote has configured push mappings")
    for ref in refs:
        target = _extract_target_branch(ref, cwd)
        if any(_protected_branch(host, repo, target, default, cwd) for host, repo, default in destinations):
            raise PolicyError(f"禁止直接 push 到受保护分支 {target}；请通过已授权的 PR 合并。")


def check_pushes(payload):
    parsed = [(text, commands(text)) for text in shell_texts(payload)]
    for text, entries in parsed:
        pushes = [words for words in entries if _is_push(words)]
        if not pushes:
            continue
        has_context_change = (
            any(Path(words[0]).name in CONTEXT_COMMANDS for words in entries)
            or bool(re.search(r"\bGIT_[A-Z0-9_]+=", text))
        )
        if has_context_change:
            raise PolicyError("Run push as a separate command from its target repository without Git environment overrides")
        for words in pushes:
            _check_push(words, payload["cwd"], text)
    return parsed


def check(payload):
    if payload.get("hook_event_name") == "UserPromptSubmit":
        return _record(payload)
    return _check_merge(payload, check_pushes(payload))


if __name__ == "__main__":
    run(check)
