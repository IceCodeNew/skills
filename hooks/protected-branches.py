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

from _hook_common import PolicyError, commands, deny, parse_shell, run, shell_texts

MERGE_OPTS = {"-R", "--repo", "--match-head-commit", "-t", "--subject", "-b", "--body", "-F", "--body-file", "-A", "--author-email"}
PUSH_OPTS = {"--receive-pack", "--exec", "-o", "--push-option"}
GQL_MERGE = re.compile(r"\b(mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest)\b")


def gh_json(args, cwd):
    try:
        return json.loads(subprocess.run(["gh", *args], cwd=cwd, capture_output=True, text=True, timeout=8, check=True).stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as err:
        raise PolicyError("GitHub metadata unavailable; specify repo and PR explicitly") from err


def repository(cwd):
    d = gh_json(["repo", "view", "--json", "nameWithOwner,url"], cwd)
    return urlparse(d["url"]).hostname, d["nameWithOwner"]


def opt_vals(ws, names):
    out = []
    for i, w in enumerate(ws):
        for n in names:
            if w == n:
                if i + 1 >= len(ws):
                    raise PolicyError(f"Missing {n} value")
                out.append(ws[i + 1])
            elif w.startswith(n + "="):
                out.append(w.split("=", 1)[1])
            elif len(n) == 2 and w.startswith(n) and len(w) > 2:
                out.append(w[2:])
    return out


def _pos(args, val_opts):
    out, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a in val_opts:
            skip = True
        elif not a.startswith("-"):
            out.append(a)
    return out


def merge_target(ws, cwd):
    exe, args = Path(ws[0]).name, ws[1:]
    if exe in {"curl", "wget"} and re.search(r"/pulls/\d+/merge|" + GQL_MERGE.pattern, " ".join(ws)):
        raise PolicyError("Use gh pr merge instead of raw HTTP merge")
    if exe != "gh":
        return None
    if args and args[0].startswith("-") and "merge" in args:
        raise PolicyError("Put gh options after pr merge")
    if args[:1] == ["pr"]:
        i = 1
        while i < len(args) and args[i].startswith("-"):
            i += 2 if args[i] in {"-R", "--repo"} else 1
        args = ["pr", *args[i : i + 1], *args[1:i], *args[i + 1 :]]
    if args[:2] == ["pr", "merge"]:
        if "--disable-auto" in args and "--auto" not in args:
            return None
        sel, host = (opt_vals(args, {"-R", "--repo"}) or [os.environ.get("GH_REPO")])[-1], os.environ.get("GH_HOST", "github.com")
        pos = _pos(args[2:], MERGE_OPTS)
        tgt = pos[0] if pos else None
        if tgt and tgt.startswith("https://"):
            p = urlparse(tgt)
            if not (m := re.fullmatch(r"/([^/]+/[^/]+)/pull/(\d+)/?", p.path)):
                raise PolicyError("Unsupported PR URL")
            return p.hostname, m[1], int(m[2])
        if sel:
            bits = sel.split("/")
            if len(bits) not in {2, 3}:
                raise PolicyError("Use owner/repo for target repo")
            host, sel = (bits[0], "/".join(bits[1:])) if len(bits) == 3 else (host, sel)
        else:
            host, sel = repository(cwd)
        if not tgt or not tgt.isdecimal():
            tgt = str(gh_json(["pr", "view", *([tgt] if tgt else []), "-R", f"{host}/{sel}", "--json", "number"], cwd)["number"])
        return host, sel, int(tgt)
    if args[:1] == ["api"]:
        ep = next((v for v in args[1:] if v == "graphql" or v.startswith(("repos/", "/repos/", "https://"))), "")
        opaque = any(v == "--input" or "@" in v or v.startswith("--input=") for v in args)
        if ep.startswith("https://"):
            p = urlparse(ep)
            if p.hostname != "api.github.com":
                raise PolicyError("Use explicit api.github.com endpoint")
            ep = p.path
        if ep == "graphql":
            if opaque or GQL_MERGE.search(" ".join(args)):
                raise PolicyError("Use explicit gh pr merge; opaque GraphQL merge blocked")
            return None
        if m := re.fullmatch(r"/?repos/([^/]+/[^/]+)/pulls/(\d+)/merge", ep):
            methods = opt_vals(args, {"-X", "--method"}) or ["POST" if opaque or any(v.startswith(("-f", "-F", "--field", "--raw-field")) for v in args) else "GET"]
            if len({x.upper() for x in methods}) > 1:
                raise PolicyError("Conflicting gh api methods")
            if methods[0].upper() in {"GET", "HEAD"}:
                return None
            return (opt_vals(args, {"--hostname"}) or [os.environ.get("GH_HOST", "github.com")])[-1], m[1], int(m[2])
    return None


def state(payload, change=None):
    if not isinstance(sid := payload.get("session_id"), str) or not sid:
        raise PolicyError("Missing session identity")
    d = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "claude-safety"
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = d / (hashlib.sha256(sid.encode()).hexdigest() + ".json")
    with path.with_suffix(".lock").open("a") as lock:
        os.chmod(lock.name, 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = json.loads(path.read_text()) if path.exists() else []
        if not isinstance(data, list):
            raise PolicyError("Invalid merge auth state")
        if change is not None:
            change(data)
            with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
                json.dump(data, tmp)
            os.replace(tmp.name, path)
        return data


def record(payload):
    if payload.get("source") not in {None, "user", "sdk"} or payload.get("agent_id") or payload.get("origin", {}).get("kind") not in {None, "human"}:
        return {}
    prompt = payload.get("prompt", "")
    m = re.fullmatch(r"(允许|撤销)合并 PR #([1-9][0-9]*)\n?", prompt)
    if prompt == "撤销所有合并授权":
        state(payload, list.clear)
    elif m and m[1] == "撤销":
        state(payload, lambda d: d.__setitem__(slice(None), [k for k in d if not k.endswith(f"#{int(m[2])}")]))
    elif m:
        host, repo = repository(payload["cwd"])
        key = f"{host}/{repo}#{int(m[2])}".lower()
        state(payload, lambda d: d.append(key) if key not in d else None)
    return {}


def protected_branch(host, repo, branch, default, cwd):
    pats = json.loads(Path(__file__).with_name("protected-branches.json").read_text())
    if branch == default or any(fnmatch.fnmatchcase(branch.lower(), p) for p in pats):
        return True
    pages = gh_json(["api", "--hostname", host, f"repos/{repo}/branches?protected=true&per_page=100", "--paginate", "--slurp"], cwd)
    return any(i["name"] == branch for page in pages for i in page)


def check_merge(payload, parsed):
    if payload.get("permission_mode") not in {"bypassPermissions", None}:
        return {}
    tool, vals, cwd, targets = payload.get("tool_name", ""), payload.get("tool_input", {}), payload["cwd"], []
    if tool.endswith("__merge_pull_request"):
        targets.append(("github.com", f"{vals['owner']}/{vals['repo']}", int(vals["pullNumber"])))
    else:
        for text, entries in parsed:
            has_env = bool(re.search(r"\b(?:GH_REPO|GH_HOST)=", text))
            if has_env and re.search(r"\bgh\b.*\b(?:merge|api)\b", text):
                raise PolicyError("Run merge without inline GH_REPO/GH_HOST")
            hits = [t for ws in entries if (t := merge_target(ws, cwd))]
            if hits and (has_env or any(Path(w[0]).name in {"cd", "pushd", "export"} or (w[:2] == ["gh", "pr"] and "edit" in w) for w in entries)):
                raise PolicyError("Run merge as a separate command without context changes")
            targets.extend(hits)
    for host, repo, num in targets:
        meta = gh_json(["api", "--hostname", host, f"repos/{repo}/pulls/{num}"], cwd)
        base = meta["base"]
        if base["repo"]["full_name"].lower() != repo.lower() or meta["number"] != num:
            raise PolicyError("PR identity mismatch")
        if protected_branch(host, repo, base["ref"], base["repo"]["default_branch"], cwd) and f"{host}/{repo}#{num}".lower() not in state(payload):
            return deny(f"合并 PR #{num} 到受保护分支尚未获授权。请用普通消息申请用户回复「允许合并 PR #{num}」，勿用 AskUserQuestion；继续其他不依赖此次合并的任务。")
    return {}


def is_push(ws):
    if Path(ws[0]).name != "git" or "push" not in ws[1:]:
        return False
    i = 1
    while ws[i].startswith("-C"):
        i += 2 if ws[i] == "-C" else 1
        if i >= len(ws) or "push" not in ws[i:]:
            return True
    return ws[i] in {"push", "subtree"} or ws[i].startswith("-")


def check_push(ws, cwd, text):
    i = 1
    if ws[i] != "push":
        nodes = parse_shell(text)[1]
        if len(nodes) != 1 or nodes[0].kind != "command" or any(p.kind != "word" or p.parts for p in nodes[0].parts) or Path(nodes[0].parts[0].word).name != "git" or any(any(c in w for c in "$`~*?[]{}") for w in ws):
            raise PolicyError("Use a standalone literal git -C push command")
        while i < len(ws) and ws[i].startswith("-C"):
            d = ws[i][2:]
            if ws[i] == "-C":
                if (i := i + 1) == len(ws):
                    raise PolicyError("Missing git -C directory")
                d = ws[i]
            if d:
                cwd = (Path(cwd) / d).resolve(strict=True)
                if not cwd.is_dir():
                    raise PolicyError("git -C requires a directory")
            i += 1
        if i == len(ws) or ws[i] != "push":
            raise PolicyError("Only literal git -C options allowed before push")
    args = ws[i + 1 :]
    if any("$" in a or "`" in a for a in args):
        raise PolicyError("Use literal push remote and refspecs")
    if any(a in {"--all", "--branches", "--mirror"} for a in args):
        raise PolicyError("明确指定 push 目标分支，避免批量写入受保护分支。")
    if any(a == "--repo" or a.startswith("--repo=") for a in args):
        raise PolicyError("Specify push remote positionally")
    pos = _pos(args, PUSH_OPTS)
    remote, refs = pos[0] if pos else "origin", pos[1:]
    urls = subprocess.check_output(["git", "remote", "get-url", "--push", "--all", remote], cwd=cwd, text=True).splitlines() if ":" not in remote and "/" not in remote else [remote]
    dests = []
    for url in urls:
        if url.startswith("git@"):
            host, repo = url[4:].split(":", 1)
        else:
            p = urlparse(url)
            host, repo = p.hostname, p.path.lstrip("/")
            if p.scheme == "entire" and repo.startswith("gh/"):
                host, repo = "github.com", repo.removeprefix("gh/")
        repo = repo.removesuffix(".git")
        if not host or len(repo.split("/")) != 2:
            raise PolicyError("Cannot resolve the push destination repository")
        dests.append((host, repo, gh_json(["api", "--hostname", host, f"repos/{repo}"], cwd)["default_branch"]))
    if not refs and "--tags" in args:
        return
    if not refs:
        raise PolicyError("明确指定 push 目标分支。")
    if any(":" not in r for r in refs):
        m = subprocess.run(["git", "config", "--get-all", f"remote.{remote}.push"], cwd=cwd, capture_output=True, text=True, check=False)
        if m.returncode not in {0, 1} or m.stdout.strip():
            raise PolicyError("Use source:refs/heads/destination when remote has configured push mappings")
    for ref in refs:
        tgt = ref.lstrip("+").rsplit(":", 1)[-1].removeprefix("refs/heads/")
        if tgt == "HEAD":
            tgt = subprocess.check_output(["git", "symbolic-ref", "--short", "HEAD"], cwd=cwd, text=True).strip()
        if not tgt or any(c in tgt for c in "*?["):
            raise PolicyError("Use an explicit target branch for git push")
        if any(protected_branch(h, r, tgt, d, cwd) for h, r, d in dests):
            raise PolicyError(f"禁止直接 push 到受保护分支 {tgt}；请通过已授权的 PR 合并。")


def check_pushes(payload):
    parsed = [(text, commands(text)) for text in shell_texts(payload)]
    for text, entries in parsed:
        pushes = [w for w in entries if is_push(w)]
        if pushes and any(Path(w[0]).name in {"cd", "pushd", "export"} for w in entries):
            raise PolicyError("Run push separately from its target repo")
        for w in pushes:
            check_push(w, payload["cwd"], text)
    return parsed


def check(payload):
    return record(payload) if payload.get("hook_event_name") == "UserPromptSubmit" else check_merge(payload, check_pushes(payload))


if __name__ == "__main__":
    run(check)
