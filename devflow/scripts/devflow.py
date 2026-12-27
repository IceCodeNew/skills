#!/usr/bin/env python3
import argparse
import hashlib
import io
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tarfile
import time
from collections import Counter
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from html import escape
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory, mkdtemp
from urllib.parse import parse_qs, quote, urlencode, urlsplit

MIN_PYTHON, MIN_GIT = (3, 10), (2, 31)
BRANCH_NAME, SNAP_FILE, DATA_DIR, ENTRY_FILE = "_local/devflow", "workflow.tar.age", "devflow", "AGENTS.md"
BRANCH = f"refs/heads/{BRANCH_NAME}"
SKILL_DIR = Path(__file__).resolve().parents[1]
ASSETS, CLI, FORMAT_REF = SKILL_DIR / "assets", Path(__file__).resolve(), SKILL_DIR / "references/format.md"
FLOW_FILE, STAGE_FILE, CONFIG_KEY, DEF_TARGETS = "flow.json", "STAGE.md", "devflow.pointer", "devflow.syncDefault"
STAGE_ID, PLACEHOLDER = re.compile(r"[a-z][a-z0-9-]{0,31}"), re.compile(r"\{\{.*?\}\}", re.DOTALL)
SCHEMAS = {
    "环节": {"id": str, "title": str, "summary": str, "enabled": bool, "confirm": bool, "on_failure": (str, type(None))},
    "任务类型": {"id": str, "title": str, "summary": str, "stages": list},
}
MARKER, CHAINED, BEGIN, END = b"#!/bin/sh\n# devflow pre-push guard:", "pre-push.devflow-chained", "<!-- devflow:begin -->", "<!-- devflow:end -->"
# Strip Git hook env overrides; fixed author/UTC keep identity out of _local/devflow.
REPO_OVERRIDES = {
    "GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_GRAFT_FILE", "GIT_SHALLOW_FILE", "GIT_PREFIX", "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS", "GIT_IMPLICIT_WORK_TREE",
    "GIT_REPLACE_REF_BASE", "GIT_NAMESPACE", "GIT_CONFIG",
}
COMMIT_ENV = {"GIT_AUTHOR_NAME": "devflow", "GIT_AUTHOR_EMAIL": "devflow@localhost", "GIT_COMMITTER_NAME": "devflow", "GIT_COMMITTER_EMAIL": "devflow@localhost"}
PTR_STATES = {"current": "已写入", "ambiguous": "指引标记异常，先手动修正", "outdated": "指引块已过时，运行 {command} 更新", "missing": "缺少指引块，运行 {command} 重新写入"}
BLOCK = f"{BEGIN}\n## 项目开发流程\n\n在 git 仓库中开始任务前运行 `git rev-parse --path-format=absolute --git-common-dir`；若输出目录下存在 `{DATA_DIR}/{ENTRY_FILE}`，完整阅读并遵循（仅存本机，勿入库）。\n{END}\n"
MAX_BODY, STEP_S, FADE, NO_FAIL, DEF_STAGE = 1024 * 1024, 1.3, 0.12, "_none", "ci"
SEC_HDRS = {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'", "Referrer-Policy": "origin", "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"}
MSGS = {"saved": ("ok", "已保存。"), "unchanged": ("ok", "无变化。"), "invalid": ("warn", "未生效，先修正问题。")}
STYLES = {
    "node": {"idle": "background:var(--card);border-color:var(--line);box-shadow:0 0 0 0 transparent;", "active": "background:var(--accent-soft);border-color:var(--accent);box-shadow:0 0 0 4px var(--accent-ring);", "failed": "background:var(--bad-soft);border-color:var(--bad);box-shadow:0 0 0 4px var(--bad-ring);", "done": "background:var(--good-soft);border-color:var(--good);box-shadow:0 0 0 0 transparent;"},
    "edge": {"idle": "color:var(--edge);opacity:.5;", "hot": "color:var(--bad);opacity:1;"},
    "cap": {"hidden": "opacity:0;transform:translateY(.25rem);", "shown": "opacity:1;transform:none;"},
}


class DevflowError(Exception):
    pass


def run(cmd, cwd, *, input=None, env=None, check=True):
    if cmd[0] == "git":
        env = {k: v for k, v in (os.environ if env is None else env).items() if k not in REPO_OVERRIDES}
    try:
        res = subprocess.run(cmd, cwd=cwd, input=input, env=env, capture_output=True, check=False)
    except FileNotFoundError as err:
        raise DevflowError(f"无法启动 {cmd[0]}，请检查 PATH：{err}") from err
    if check and res.returncode != 0:
        raise DevflowError(f"命令 {' '.join(cmd[:3])} 失败：{res.stderr.decode(errors='replace').strip()}")
    return res.stdout if check else res


@dataclass(frozen=True)
class Repo:
    top: Path
    common_dir: Path
    data_dir: Path
    workflow_dir: Path
    entry_file: Path

    @contextmanager
    def edit(self):
        self.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.data_dir / "edit.lock").open("a+b") as lock:
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except (BlockingIOError, PermissionError) as err:
                raise DevflowError("流程正在由其他会话修改，请刷新重试。") from err
            yield

    def git(self, *args, input=None, env=None):
        return os.fsdecode(run(["git", *args], self.top, input=input, env=env).removesuffix(b"\n"))

    def git_opt(self, *args):
        res = run(["git", *args], self.top, check=False)
        return res.stdout if res.returncode == 0 else None

    def cfg(self, key, *, all_values=False):
        if all_values:
            out = self.git_opt("config", "--local", "--null", "--get-all", key)
            return [os.fsdecode(v) for v in out.split(b"\0") if v] if out else []
        out = self.git_opt("config", "--local", "--get", key)
        return os.fsdecode(out.removesuffix(b"\n")) if out is not None else None

    def tip(self, ref=BRANCH):
        out = self.git_opt("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        return os.fsdecode(out.removesuffix(b"\n")) if out is not None else None

    def keys(self):
        ident, rec = self.cfg("devflow.identity"), self.cfg("devflow.recipient")
        if ident is None or rec is None:
            raise DevflowError("未初始化 devflow，先运行 init。")
        return Path(ident), rec

    def read_snap(self, commit, keys):
        if not keys[0].is_file():
            raise DevflowError(f"身份文件 {keys[0]} 不存在。")
        return run(["age", "--decrypt", "--identity", str(keys[0])], self.top, input=run(["git", "cat-file", "blob", f"{commit}:{SNAP_FILE}"], self.top))

    def write_snap(self, packed, keys, parent, rb):
        ident, rec = keys
        if run(["age-keygen", "-y", str(ident)], self.top).decode().strip() != rec:
            raise DevflowError("devflow.recipient 与身份文件公钥不符。")
        blob = self.git("hash-object", "-w", "--stdin", input=run(["age", "--encrypt", "--recipient", rec], self.top, input=packed))
        tree = self.git("mktree", input=f"100644 blob {blob}\t{SNAP_FILE}\n".encode())
        now = f"@{int(time.time())} +0000"
        c = self.git("commit-tree", "--no-gpg-sign", tree, *(["-p", parent] if parent else []), "-m", "devflow snapshot", env={**os.environ, **COMMIT_ENV, "GIT_AUTHOR_DATE": now, "GIT_COMMITTER_DATE": now})
        rb.callback(lambda: self.tip() == c and self.git("update-ref", *(["-d", BRANCH, c] if parent is None else [BRANCH, parent, c])))
        self.git("update-ref", BRANCH, c, parent or "")


def find_repo(cwd):
    ver = run(["git", "version"], cwd).decode()
    if not (m := re.search(r"(\d+)\.(\d+)", ver)) or (int(m[1]), int(m[2])) < MIN_GIT:
        raise DevflowError(f"需要 git {MIN_GIT[0]}.{MIN_GIT[1]}+。")
    try:
        top = Path(os.fsdecode(run(["git", "rev-parse", "--show-toplevel"], cwd).removesuffix(b"\n")))
        common = Path(os.fsdecode(run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd).removesuffix(b"\n")))
    except DevflowError as err:
        raise DevflowError(f"不在 git 工作树中：{cwd}") from err
    data = common / DATA_DIR
    return Repo(top, common, data, data / "workflow", data / ENTRY_FILE)


def pack(directory):
    buf = io.BytesIO()
    files = sorted(p for p in directory.rglob("*") if p.is_file() and not p.is_symlink() and not any(x.startswith(".") for x in p.relative_to(directory).parts))
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as arc:
        for p in files:
            data = p.read_bytes()
            info = tarfile.TarInfo(p.relative_to(directory).as_posix())
            info.size, info.mode, info.mtime = len(data), 0o644, 0
            arc.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def unpack(data, dst):
    root = dst.resolve()
    with tarfile.open(fileobj=io.BytesIO(data)) as arc:
        for m in arc.getmembers():
            parts = PurePosixPath(m.name).parts
            bad = not m.isfile() or not parts or m.name.startswith("/") or ".." in parts or "\\" in m.name or ":" in m.name
            target = root.joinpath(*parts).resolve() if not bad else root
            if bad or not target.is_relative_to(root) or target == root:
                raise DevflowError(f"快照含非法条目：{m.name}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(arc.extractfile(m).read())


def _parse_list(items, label):
    schema, out = SCHEMAS[label], []
    for i, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise DevflowError(f"{FLOW_FILE} 第 {i} 个{label}非对象。")
        for k, kind in schema.items():
            if k not in item or not isinstance(item[k], kind):
                raise DevflowError(f"{FLOW_FILE} 第 {i} 个{label}字段 {k} 无效。")
        if not STAGE_ID.fullmatch(item["id"]) or ("stages" in schema and not all(isinstance(s, str) for s in item["stages"])):
            raise DevflowError(f"{FLOW_FILE} 第 {i} 个{label} id 或 stages 无效。")
        out.append({k: item[k] for k in schema})
    return out


def load_flow(directory):
    try:
        raw = json.loads((directory / FLOW_FILE).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError) as err:
        raise DevflowError(f"读取 {FLOW_FILE} 失败：{err}") from err
    if not isinstance(raw, dict) or not isinstance(raw.get("stages"), list) or not isinstance(routes := raw.get("routes", []), list):
        raise DevflowError(f"{FLOW_FILE} 结构无效。")
    return _parse_list(raw["stages"], "环节"), _parse_list(routes, "任务类型")


def fail_tgt(seq, s):
    return None if s["on_failure"] is None or s not in seq else next((x for x in seq[: seq.index(s)] if x["id"] == s["on_failure"]), None)


def fail_ret(active, seq, s):
    if (tgt := fail_tgt(active, s)) is None:
        return None
    path = seq if tgt in seq and s in seq else active
    return tgt, path[path.index(tgt) + 1 : path.index(s)]


def _title(p):
    with p.open(encoding="utf-8") as f:
        ln = f.readline()
    return ln[2:].strip() if ln.startswith("# ") else p.stem


def plugins(directory, sid):
    folder = directory / "stages" / sid / "plugins"
    return [(p.name, p, _title(p)) for p in sorted(folder.glob("*.md")) if p.is_file() and not p.name.startswith(".")] if folder.is_dir() else []


def problems(directory):
    try:
        stages, routes = load_flow(directory)
    except DevflowError as err:
        return [str(err)]
    ids, active = [s["id"] for s in stages], [s for s in stages if s["enabled"]]
    ph = lambda p: len(PLACEHOLDER.findall(p.read_text(encoding="utf-8")))
    found = [
        *(f"环节 {s['id']} 重复。" for s in stages if ids.count(s["id"]) > 1),
        *(f"环节 {s['id']} 缺名称。" for s in stages if not s["title"].strip()),
        *(f"环节 {s['id']} 缺 {STAGE_FILE}。" for s in stages if not (directory / "stages" / s["id"] / STAGE_FILE).is_file()),
        *(["至少启用一个环节。"] if not active else []),
        *(f"「{s['title']}」的 on_failure={s['on_failure']} 无效。" for s in active if s["on_failure"] is not None and fail_tgt(active, s) is None),
        *(f"「{s['title']}」说明有 {c} 处待填写。" for s in active if (d := directory / "stages" / s["id"] / STAGE_FILE).is_file() and (c := ph(d))),
        *(f"「{s['title']}」插件 {n} 有 {c} 处待填写。" for s in active for n, p, _ in plugins(directory, s["id"]) if (c := ph(p))),
    ]
    if not routes:
        return found
    rids, known, cov = [r["id"] for r in routes], set(ids), {sid for r in routes for sid in r["stages"]}
    return found + [
        *(f"任务类型 {r['id']} 重复。" for r in routes if rids.count(r["id"]) > 1),
        *(f"任务类型 {r['id']} 缺名称。" for r in routes if not r["title"].strip()),
        *(f"任务类型「{r['title']}」含不存在环节 {sid}。" for r in routes for sid in r["stages"] if sid not in known),
        *(f"任务类型「{r['title']}」无启用环节。" for r in routes if not any(s["id"] in set(r["stages"]) for s in active)),
        *(f"环节「{s['title']}」已启用但不属于任何任务类型。" for s in active if s["id"] not in cov),
    ]


def _write_md(p, body):
    text = body.replace("\r\n", "\n").replace("\r", "\n")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")


def plugin_templates(sid):
    root, rec = ASSETS / "plugins", list(dict.fromkeys(("common", sid)))
    grps = {p.name: p for p in root.iterdir() if p.is_dir() and not p.is_symlink()}
    return [(f"{g}/{p.name}", _title(p), p, g in rec) for g in [x for x in rec if x in grps] + sorted(grps.keys() - set(rec)) for p in sorted(grps[g].glob("*.md"))]


def _find(items, iid, label):
    if x := next((i for i in items if i["id"] == iid), None):
        return x
    raise DevflowError(f"找不到{label} {iid}。")


def add_plugin(directory, sid, key):
    _find(load_flow(directory)[0], sid, "环节")
    if (tmpl := next((t for t in plugin_templates(sid) if t[0] == key), None)) is None:
        raise DevflowError(f"环节 {sid} 无插件模板 {key}。")
    stem, ex = tmpl[2].stem, {n.casefold() for n, _, _ in plugins(directory, sid)}
    name = next(n for n in (f"{stem}.md", *(f"{stem}-{i}.md" for i in range(2, len(ex) + 3))) if n.casefold() not in ex)
    path = directory / "stages" / sid / "plugins" / name
    _write_md(path, tmpl[2].read_text(encoding="utf-8"))
    return path


def apply_edit(directory, action, form, stage_ids=None):
    stages, routes = load_flow(directory)
    if action == "stage":
        _find(stages, form.get("stage", ""), "环节").update(title=form.get("title", "").strip(), summary=" ".join(form.get("summary", "").split()), enabled="enabled" in form, confirm="confirm" in form, on_failure=form.get("on_failure") or None)
    elif action == "route":
        op = form.get("op", "")
        if op == "delete":
            routes.remove(_find(routes, form.get("route", ""), "任务类型"))
        elif op in ("create", "update"):
            wanted = set(stage_ids or [])
            ordered = [s["id"] for s in stages if s["id"] in wanted]
            if unk := wanted.difference(ordered):
                raise DevflowError("找不到环节：" + "、".join(sorted(unk)))
            fields = {"title": form.get("title", "").strip(), "summary": " ".join(form.get("summary", "").split()), "stages": ordered}
            if op == "update":
                _find(routes, form.get("route", ""), "任务类型").update(fields)
            else:
                taken = {r["id"] for r in routes}
                routes.append({"id": next(f"type-{n}" for n in range(1, len(taken) + 2) if f"type-{n}" not in taken), **fields})
        else:
            raise DevflowError(f"未知操作：{op}")
    elif action == "doc":
        sid = form.get("stage", "")
        _find(stages, sid, "环节")
        return _write_md(directory / "stages" / sid / STAGE_FILE, form.get("body", ""))
    elif action == "plugin":
        sid, op = form.get("stage", ""), form.get("op", "")
        if op == "template":
            return add_plugin(directory, sid, form.get("template", ""))
        _find(stages, sid, "环节")
        stem = form.get("name", "").strip().removesuffix(".md")
        if not (0 < len(stem) <= 48 and not stem.startswith(("-", "_")) and all(c.isalnum() or c in "-_" for c in stem)):
            raise DevflowError("插件文件名无效。")
        p = directory / "stages" / sid / "plugins" / f"{stem}.md"
        if op == "create":
            if p.exists():
                raise DevflowError(f"插件 {p.name} 已存在。")
            return _write_md(p, form.get("body", ""))
        if op in ("update", "delete"):
            if not p.is_file():
                raise DevflowError(f"找不到插件 {p.name}。")
            return p.unlink() if op == "delete" else _write_md(p, form.get("body", ""))
        raise DevflowError(f"未知操作：{op}")
    (directory / FLOW_FILE).write_text(json.dumps({"stages": stages, **({"routes": routes} if routes else {})}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def render_entry(directory, editable, entry_file, flow):
    def distinct(items):
        cnt, out = Counter(x["title"] for x in items), []
        for x in items:
            t = x["title"]
            if cnt[t] > 1:
                while (t := f"{t}（{x['id']}）") in cnt:
                    pass
            out.append({**x, "title": t} if t != x["title"] else x)
        return out

    def grp(pairs):
        g = {}
        for r, k in pairs:
            g.setdefault(k, []).append(r)
        return [(k, "".join(f"「{r['title']}」" for r in rs if r is not None)) for k, rs in g.items()]

    cell = lambda t: " ".join(t.splitlines()).replace("|", "\\|")
    active = distinct([s for s in flow[0] if s["enabled"]])
    types = [(r, [s for s in active if s["id"] in set(r["stages"])]) for r in distinct(flow[1])]
    paths, cli_q = list(types) or [(None, active)], shlex.quote(str(CLI))
    rule = "改文件先按「任务类型」选类并仅经其所列环节（多类选最多者，均不符按首类并说明；不改文件仅明确适用时启用）。" if types else "改文件按表序经各环节；不改文件不用本流程。"
    lines = [
        "# 本项目的开发流程", "",
        f"本文件由 devflow 据 `{editable}` 生成（仅存本机，勿手改或入库）。修改用 `python3 {cli_q} edit -- <命令>`（或无他写入者时手改后 `python3 {cli_q} save`），网页用 `python3 {cli_q} serve`，格式和校验规则见 `{FORMAT_REF}`。", "",
        rule + "进入环节先读说明与全部插件（冲突以插件为准）；路径失效重读本入口。在已有授权内执行，确认点等用户确认，流程不授额外权限。", "",
        f"委派优先选支持创建子任务、查询状态、获取结果、取消任务且子会话可读本机入口的服务，无则当前会话完成；在委派内容中写明本文件的路径 `{entry_file}`，勿复制正文，跟踪核实结果。", "",
        "环节未通过回退时带回原因先复现确认（无法复现则停并告知）；回退期间按失败环节指定的路径执行并保留确认点，重新通过后再按原任务类型继续。", "",
        "| 顺序 | 环节 | 完成后等待用户确认 | 未通过时回到 |", "| --- | --- | --- | --- |",
        *(f"| {n} | {cell(s['title'])} | {'是' if s['confirm'] else '否'} | {cell(t['title']) if (t := fail_tgt(active, s)) else '—'} |" for n, s in enumerate(active, 1)),
    ]
    if types:
        lines += ["", "## 任务类型", "", "| 任务类型 | 适用的请求 | 经过的环节 |", "| --- | --- | --- |",
                  *(f"| {cell(r['title'])} | {cell(r['summary'])} | {cell(' → '.join(s['title'] for s in seq))} |" for r, seq in types)]
    for i, s in enumerate(active, 1):
        lines += ["", f"## {i}. {s['title']}", "", *([s["summary"], ""] if s["summary"] else []), f"- 说明文件：`{directory / 'stages' / s['id'] / STAGE_FILE}`"]
        lines += ["- 插件文件：", *(f"  - `{p}`：{t}" for _, p, t in found)] if (found := plugins(directory, s["id"])) else ["- 插件文件：无"]
        ag = grp([(r, seq[j + 1]["title"] if (j := seq.index(s)) + 1 < len(seq) else None) for r, seq in paths if s in seq])
        if len(ag) == 1:
            nxt = ag[0][0]
            after = ("汇报结果，等用户确认后结束。" if s["confirm"] else "汇报结果，流程结束。") if nxt is None else (f"汇报产出，等用户确认后再进入「{nxt}」。" if s["confirm"] else f"进入「{nxt}」。")
        else:
            pfx, end = ("汇报产出，等用户确认后按任务类型继续：" if s["confirm"] else "按任务类型继续："), ("流程结束" if s["confirm"] else "汇报结果，流程结束")
            after = pfx + "；".join(f"{nm}{f'进入「{nx}」' if nx else end}" for nx, nm in ag) + "。"
        lines.append(f"- 完成后：{after}")
        if t := fail_tgt(active, s):
            fg = grp([(r, tuple(x["title"] for x in fail_ret(active, seq, s)[1])) for r, seq in paths if s in seq])
            fail = f"回到「{t['title']}」，修正后{f'依次重新经过{"".join(f"「{x}」" for x in fg[0][0])}，' if fg[0][0] else ''}再回到本环节。" if len(fg) == 1 else f"回到「{t['title']}」，修正后按任务类型继续：" + "；".join(f"{nm}依次重新经过{''.join(f'「{x}」' for x in ts)}，再回到本环节" if ts else f"{nm}直接回到本环节" for ts, nm in fg) + "。"
            lines.append(f"- 未通过时：{fail}")
    return "\n".join(lines) + "\n"


def guard_state(repo):
    listing, sep = repo.git_opt("worktree", "list", "--porcelain", "-z"), b"\0"
    if listing is None:
        listing, sep = run(["git", "worktree", "list", "--porcelain"], repo.top), b"\n"
        if any(f and not f.startswith((b"worktree ", b"HEAD ", b"branch ", b"detached", b"bare", b"locked", b"prunable")) for f in listing.split(sep)):
            raise DevflowError("需 Git 2.36+ 检查工作树。")
    roots = [repo.top]
    for rec in listing.split(sep * 2):
        if (first := rec.split(sep, 1)[0]).startswith(b"worktree "):
            top = Path(os.fsdecode(first[9:]))
            if sep == b"\n" and not top.is_dir():
                raise DevflowError("需 Git 2.36+ 检查工作树。")
            if top != repo.top and top.is_dir():
                roots.append(top)
    exp = (ASSETS / "pre-push").read_text(encoding="utf-8").replace("@GUARDED_REF@", BRANCH).encode("utf-8")
    helper, wrap, ext, common = repo.data_dir / "pre-push-guard", (ASSETS / "pre-push-wrapper").read_bytes(), [], repo.common_dir.resolve()
    hooks = dict.fromkeys(Path(os.fsdecode(run(["git", "rev-parse", "--path-format=absolute", "--git-path", "hooks"], t).removesuffix(b"\n"))) / "pre-push" for t in roots)
    ok_x = lambda p: not p.is_symlink() and p.is_file() and os.access(p, os.X_OK)
    for hook in hooks:
        if not hook.parent.resolve().is_relative_to(common):
            if not (ok_x(hook) and hook.read_bytes().startswith(wrap) and ok_x(helper) and helper.read_bytes() == exp):
                return False, hook, f"core.hooksPath 指向 {hook.parent}，按 references/hooks.md 接入。"
            ext.append(str(hook))
        elif not ok_x(hook) or hook.read_bytes() != exp:
            return False, hook, f"{hook} 缺失、不可执行或内容不符，请运行 guard。"
    return True, next(iter(hooks)), ("外部管理：" + "、".join(ext) if ext else None)


def guard_install(repo):
    def write_one(p, script, *, chain):
        if p.is_symlink():
            raise DevflowError(f"{p} 是符号链接，按 references/hooks.md 接入。")
        with TemporaryDirectory(dir=p.parent) as tmp:
            rep = Path(tmp) / "pre-push"
            rep.write_bytes(script)
            rep.chmod(0o755)
            if not chain or not p.exists() or p.read_bytes().startswith(MARKER):
                return rep.replace(p)
            ch = p.with_name(CHAINED)
            try:
                ch.hardlink_to(p)
            except FileExistsError as err:
                raise DevflowError(f"{p} 与 {ch} 共存。") from err
            try:
                rep.replace(p)
            except OSError:
                ch.unlink()
                raise

    hook = Path(repo.git("rev-parse", "--path-format=absolute", "--git-path", "hooks")) / "pre-push"
    script = (ASSETS / "pre-push").read_text(encoding="utf-8").replace("@GUARDED_REF@", BRANCH).encode("utf-8")
    try:
        repo.data_dir.mkdir(parents=True, exist_ok=True)
        write_one(repo.data_dir / "pre-push-guard", script, chain=False)
        if hook.parent.resolve().is_relative_to(repo.common_dir.resolve()):
            hook.parent.mkdir(parents=True, exist_ok=True)
            write_one(hook, script, chain=True)
    except OSError as err:
        raise DevflowError(f"安装推送保护失败：{err}") from err
    return guard_state(repo)


def block_state(src):
    text = (src.read_text(encoding="utf-8") if src.is_file() else "") if isinstance(src, Path) else src
    if BEGIN not in text and END not in text:
        return "missing"
    if text.count(BEGIN) != 1 or text.count(END) != 1 or text.index(END) < text.index(BEGIN):
        return "ambiguous"
    return "current" if BLOCK in text.replace("\r\n", "\n") else "outdated"


def _repo_ptrs(repo):
    top, common, files, blocked = repo.top.resolve(), repo.common_dir.resolve(), [], []
    is_git = lambda p: p.is_relative_to(common) or ".git" in (x.casefold() for x in p.parts)
    for p in dict.fromkeys(x.resolve() for x in [top / "AGENTS.md", *(c for c in (top / "CLAUDE.md", top / ".claude/CLAUDE.md") if c.is_file())]):
        (blocked if not p.is_relative_to(top) or is_git(p) else files).append(p)
    return files, blocked, is_git


def pointer_sync(repo, target_file):
    files, blocked, is_git = _repo_ptrs(repo)
    if target_file is None:
        if blocked:
            raise DevflowError(f"默认说明文件指向工作树以外或 Git 内部路径 {blocked[0]}。")
    else:
        tgt = target_file.expanduser().resolve()
        if is_git(tgt):
            raise DevflowError(f"不能写入 Git 内部路径：{tgt}")
        files = [tgt]
    plans = []
    for p in files:
        text = p.read_bytes().decode("utf-8") if p.exists() else ""
        if (st := block_state(text)) == "ambiguous":
            raise DevflowError(f"{p} 标记异常，先手动修正。")
        if st == "current":
            plans.append((p, None))
            continue
        nl = "\r\n" if text.partition("\n")[0].endswith("\r") else "\n"
        blk = BLOCK.replace("\n", nl)
        if st == "missing":
            upd = text + ("" if not text else (nl if text.endswith("\n") else nl * 2)) + blk
        else:
            after = text[text.index(END) + len(END) :]
            upd = text[: text.index(BEGIN)] + blk + (after.removeprefix("\r\n") if after.startswith("\r\n") else after.removeprefix("\n"))
        plans.append((p, upd))
    top, res = repo.top.resolve(), []
    for p, upd in plans:
        if upd is not None:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(upd, encoding="utf-8", newline="")
        if target_file is not None:
            val = p.relative_to(top).as_posix() if p.is_relative_to(top) else str(p)
            if val not in repo.cfg(CONFIG_KEY, all_values=True):
                repo.git("config", "--local", "--add", CONFIG_KEY, val)
        res.append((p, upd is not None))
    if target_file is None:
        repo.git("config", "--local", DEF_TARGETS, "true")
    return res


def _rm_quiet(d):
    try:
        shutil.rmtree(d)
    except OSError as err:
        print(f"未能清理 {d}：{err}", file=sys.stderr)


def _publish(repo, packed, keys, parent, prev, *, update_working=False):
    changed, fp, tmp = prev != packed, hashlib.sha256(packed).hexdigest(), Path(mkdtemp(dir=repo.data_dir))
    try:
        cand = tmp / "workflow"
        unpack(packed, cand)
        if found := [e.replace(str(cand), str(repo.workflow_dir)) for e in problems(cand)]:
            return "invalid", found
        try:
            with ExitStack() as rb:
                if update_working:
                    wk = tmp / "working"
                    unpack(packed, wk)
                    if repo.workflow_dir.exists():
                        bak = repo.workflow_dir.rename(tmp / "previous")
                        rb.callback(bak.rename, repo.workflow_dir)
                    wk.rename(repo.workflow_dir)
                    rb.callback(repo.workflow_dir.rename, wk)
                pub = repo.data_dir / "published" / fp
                pub.parent.mkdir(mode=0o700, exist_ok=True)
                if pub.is_dir() and pack(pub) != packed:
                    dmg = pub.rename(cand.with_name("damaged"))
                    rb.callback(dmg.rename, pub)
                if not pub.exists():
                    cand.rename(pub)
                    rb.callback(pub.rename, cand)
                staged = tmp / "entry"
                staged.write_text(render_entry(pub, repo.workflow_dir, repo.entry_file, load_flow(pub)), encoding="utf-8")
                if changed:
                    repo.write_snap(packed, keys, parent, rb)
                staged.replace(repo.entry_file)
                rb.pop_all()
        except OSError as err:
            raise DevflowError(f"无法发布入口：{err}") from err
        if changed and prev is not None and (old := repo.data_dir / "published" / hashlib.sha256(prev).hexdigest()).is_dir():
            _rm_quiet(old)
    finally:
        _rm_quiet(tmp)
    return ("saved" if changed else "unchanged"), []


def save_workflow(repo):
    if not repo.workflow_dir.is_dir():
        raise DevflowError("无工作副本，先 init 或 load。")
    keys, parent = repo.keys(), repo.tip()
    if not keys[0].is_file():
        raise DevflowError(f"身份文件 {keys[0]} 不存在。")
    return _publish(repo, pack(repo.workflow_dir), keys, parent, repo.read_snap(parent, keys) if parent else None)


def _render_page(repo, directory, rev, query):
    opts = lambda items: "".join(f'<option value="{escape(v)}"{" selected" if c else ""}>{escape(t)}</option>' for v, t, c in items)
    form = lambda act, body, cls="block", id_="", **hid: f'<form method="post" action="{act}" class="{cls}"{f""" id="{escape(id_)}" """.rstrip() if id_ else ""}>{"".join(f"""<input type="hidden" name="{k}" value="{escape(v)}">""" for k, v in hid.items())}{body}</form>'

    def kf(name, states, styles):
        w, stops = 100 / len(states), {}
        for i, st in enumerate(states):
            stops.setdefault(st, []).extend([f"{0.0 if i == 0 else i * w + w * FADE:.3f}%", f"{100.0 if i == len(states) - 1 else (i + 1) * w - w * FADE:.3f}%"])
        return f"@keyframes {name}{{" + " ".join(f"{','.join(p)}{{{styles[s]}}}" for s, p in stops.items()) + "}"

    try:
        stages, routes = load_flow(directory)
    except DevflowError:
        stages, routes = [], []
    active, sid = [s for s in stages if s["enabled"]], query.get("stage")
    pos = {s["id"]: i for i, s in enumerate(active)}
    route = next((r for r in routes if r["id"] == query.get("route")), routes[0]) if routes else None
    seq = [s for s in active if s["id"] in set(route["stages"])] if route else active
    edges = []
    for src, dst in sorted([(i, pos[t["id"]]) for i, s in enumerate(active) if (t := fail_tgt(active, s)) is not None], key=lambda p: p[0] - p[1]):
        edges.append((src, dst, next(ln for ln in range(1, len(edges) + 2) if not any(el == ln and et <= src and dst <= es for es, et, el in edges))))
    choices = [e for e in edges if active[e[0]] in seq]
    demo = None if query.get("fail") == NO_FAIL or not choices else next((e for w in (query.get("fail"), DEF_STAGE) for e in choices if active[e[0]]["id"] == w), max(choices, key=lambda e: e[0]))
    fails = [(NO_FAIL, "不演示失败", demo is None), *((active[e[0]]["id"], f"「{active[e[0]]['title']}」未通过", e == demo) for e in choices)]
    rfield = f'<label class="field">任务类型<select name="route">{opts([(r["id"], r["title"], r["id"] == route["id"]) for r in routes])}</select></label>' if route else ""
    picker = f'<form method="get" class="demo-picker">{rfield}<label class="field">演示失败<select name="fail">{opts(fails)}</select></label>{f"""<input type="hidden" name="stage" value="{escape(sid)}">""" if sid else ""}<button type="submit" class="secondary">播放</button></form>'
    p_html, p_css = picker + '<p class="hint">无启用环节。</p>', ""
    if seq:
        slots, passed, path_items = [], set(), []
        enter = lambda s, cap, hot=False: (slots.append((cap, {pos[s["id"]]: "active"}, hot)), passed.add(pos[s["id"]]), path_items.append(s["title"]))
        failing = active[demo[0]] if demo else None
        stop = seq.index(failing) + 1 if failing else len(seq)
        for s in seq[:stop]:
            enter(s, f"进入「{s['title']}」")
        if failing is not None:
            tgt, mid = fail_ret(active, seq, failing)
            slots.append((f"「{failing['title']}」未通过，回到「{tgt['title']}」", {demo[0]: "failed"}, True))
            path_items[-1] += "（未通过）"
            enter(tgt, f"在「{tgt['title']}」修正", True)
            for s in [*mid, failing]:
                enter(s, f"{'重新进入' if pos[s['id']] in passed else '进入'}「{s['title']}」")
            for s in seq[stop:]:
                enter(s, f"进入「{s['title']}」")
        slots.append(("流程完成", {i: "done" for i in sorted(passed)}, False))
        path_items.append("完成")
        nodes = [
            f'<article class="node n{i}{"" if s in seq else " skip"}"><span class="step">{i + 1}</span><div class="node-body"><h3><a href="?stage={quote(s["id"])}#edit">{escape(s["title"])}</a></h3>'
            + (f'<p class="summary">{escape(s["summary"])}</p>' if s["summary"] else "")
            + (f'<p class="tags">{"".join(tgs)}</p>' if (tgs := (['<span class="tag gate">待确认</span>'] if s["confirm"] else []) + ([f'<span class="tag">插件 {c}</span>'] if (c := len(plugins(directory, s["id"]))) else []) + ([f'<span class="tag back">↩ {escape(t["title"])}</span>'] if (t := fail_tgt(active, s)) else [])) else "")
            + "</div></article>"
            for i, s in enumerate(active)
        ]
        lanes = max((e[2] for e in edges), default=0)
        p_html = f'{picker}<div class="flow">{"".join(nodes)}{"".join(f"""<div class="edge e{n}{" demo" if e == demo else ""}" aria-hidden="true"></div>""" for n, e in enumerate(edges))}</div><p class="captions" aria-hidden="true">{"".join(f"<span class=c{n}>{escape(s[0])}</span>" for n, s in enumerate(slots))}</p><p class="path">演示路径：{escape(" → ".join(path_items))}</p>'
        p_css = "\n".join([
            f".preview{{--cycle:{len(slots) * STEP_S:.1f}s;}} .flow{{grid-template-columns:minmax(0,1fr){f' repeat({lanes},var(--lane))' if lanes else ''};}}",
            *(r for i in range(len(active)) for r in (f".flow .n{i}{{grid-row:{i + 1};animation-name:node{i};}}", kf(f"node{i}", [s[1].get(i, "idle") for s in slots], STYLES["node"]))),
            *(f".flow .e{n}{{grid-row:{t + 1}/{s + 2};grid-column:2/span {ln};}}" for n, (s, t, ln) in enumerate(edges)),
            *((".flow .edge.demo{animation-name:demo-edge;}", kf("demo-edge", ["hot" if s[2] else "idle" for s in slots], STYLES["edge"])) if demo else ()),
            *(r for n in range(len(slots)) for r in (f".captions .c{n}{{animation-name:cap{n};}}", kf(f"cap{n}", ["shown" if j == n else "hidden" for j in range(len(slots))], STYLES["cap"]))),
        ])
    del_btn = lambda lbl: f'<details class="confirm-delete"><summary>{lbl}</summary><button type="submit" name="op" value="delete" class="danger">确认删除</button></details>'
    checks = lambda ch: '<fieldset class="stage-checks"><legend>经过的环节</legend>' + "".join(f'<label class="check"><input type="checkbox" name="stages" value="{escape(s["id"])}"{" checked" if s["id"] in ch else ""}> {escape(s["title"])}{"" if s["enabled"] else "（停用）"}</label>' for s in stages) + "</fieldset>"
    if (sel := next((s for s in stages if s["id"] == sid), None)) is not None:
        doc = directory / "stages" / sid / STAGE_FILE
        sp = [
            f'<section class="panel" id="edit"><p><a href="./">← 返回</a></p><h2>「{escape(sel["title"])}」说明与插件</h2>',
            form("doc", f'<label class="field">说明<textarea name="body" rows="16">{escape(doc.read_text(encoding="utf-8") if doc.is_file() else "")}</textarea></label><div class="actions"><button type="submit">保存说明</button></div>', stage=sid, revision=rev),
            "<h3>插件</h3>",
            *(form("plugin", f'<h4>{escape(t)} <code>{escape(n)}</code></h4><textarea name="body" rows="12">{escape(p.read_text(encoding="utf-8"))}</textarea><div class="actions"><button type="submit" name="op" value="update">保存插件</button>{del_btn("删除插件")}</div>', "plugin", stage=sid, revision=rev, name=n) for n, p, t in plugins(directory, sid)),
        ]
        if tmpls := plugin_templates(sid):
            t_opts = "".join(f'<optgroup label="{lbl}">' + "".join(f'<option value="{escape(k)}">{escape(t)}（{escape(k)}）</option>' for k, t, _, _ in its) + "</optgroup>" for lbl, its in [("适合本环节", [x for x in tmpls if x[3]]), ("其他模板", [x for x in tmpls if not x[3]])] if its)
            sp.append(form("plugin", f'<label class="field">从模板添加<select name="template">{t_opts}</select></label><div class="actions"><button type="submit" class="secondary">添加</button></div>', stage=sid, revision=rev, op="template"))
        side = "".join(sp) + form("plugin", '<label class="field">新建插件名<input type="text" name="name" required maxlength="48"></label><label class="field">内容<textarea name="body" rows="6"># 标题\n\n</textarea></label><div class="actions"><button type="submit" class="secondary">新建插件</button></div>', stage=sid, revision=rev, op="create") + "</section>"
    else:
        sp = ['<div class="side"><section class="panel"><h2>环节设置</h2>']
        for num, s in enumerate(stages, 1):
            ch = [("", "不回退"), *((x["id"], x["title"]) for x in stages[: num - 1] if x["enabled"])]
            if s["on_failure"] and s["on_failure"] not in {v for v, _ in ch}:
                ch.append((s["on_failure"], f"{s['on_failure']}（无效）"))
            sp.append(form("stage", f'<div class="stage-head"><span class="step">{num}</span><a class="stage-link" href="?stage={quote(s["id"])}#edit">{escape(s["title"])}</a><span class="muted">插件 {len(plugins(directory, s["id"]))}</span></div><div class="fields"><label class="field">名称<input type="text" name="title" value="{escape(s["title"])}" required maxlength="40"></label><label class="field">失败回到<select name="on_failure">{opts([(v, t, v == (s["on_failure"] or "")) for v, t in ch])}</select></label><label class="field wide">简介<input type="text" name="summary" value="{escape(s["summary"])}" maxlength="160"></label><label class="check"><input type="checkbox" name="enabled"{" checked" if s["enabled"] else ""}> 启用</label><label class="check"><input type="checkbox" name="confirm"{" checked" if s["confirm"] else ""}> 待确认</label></div><div class="actions"><button type="submit">应用</button></div>', f'stage-form{"" if s["enabled"] else " off"}', f'stage-{s["id"]}', stage=s["id"], revision=rev))
        sp += ['</section><section class="panel" id="routes"><h2>任务类型</h2>', *(form("route", f'<div class="fields"><label class="field">名称<input type="text" name="title" value="{escape(r["title"])}" required maxlength="40"></label><label class="field wide">适用请求<input type="text" name="summary" value="{escape(r["summary"])}" maxlength="160"></label></div>{checks(r["stages"])}<div class="actions"><button type="submit" name="op" value="update">应用</button>{del_btn("删除")}</div>', "stage-form", f'route-{r["id"]}', route=r["id"], revision=rev) for r in routes)]
        side = "".join(sp) + form("route", f'<div class="fields"><label class="field">新增名称<input type="text" name="title" required maxlength="40"></label><label class="field wide">适用请求<input type="text" name="summary" maxlength="160"></label></div>{checks([])}<div class="actions"><button type="submit" class="secondary">新增</button></div>', op="create", revision=rev) + "</section></div>"
    probs, (g_ok, _, g_rsn), msg, err = problems(directory), guard_state(repo), query.get("msg"), query.get("error")
    notices = ([f'<p class="flash {MSGS[msg][0]}" role="status">{escape(MSGS[msg][1])}</p>'] if msg in MSGS and not (msg == "invalid" and not probs) else []) + ([f'<p class="flash warn" role="alert">{escape(err)}</p>'] if err else []) + ([f'<p class="flash warn" role="alert">推送保护：{escape(g_rsn or "")}</p>'] if not g_ok else []) + ([f'<div class="problems" role="alert"><ul>{"".join(f"<li>{escape(p)}</li>" for p in probs)}</ul></div>'] if probs else [])
    css = (ASSETS / "page.css").read_text(encoding="utf-8")
    return f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>devflow</title><style>{css}\n{p_css}</style></head><body><header class="top"><h1>开发流程</h1><p class="meta"><code>{escape(str(repo.top))}</code> · <code>{BRANCH_NAME}</code></p></header>{f"""<div class="notices">{"".join(notices)}</div>""" if notices else ""}<main class="layout"><section class="panel preview"><h2>流程预览</h2>{p_html}</section>{side}</main></body></html>'


class EditorServer(ThreadingHTTPServer):
    daemon_threads = False  # Wait for in-flight ref update + entry publication on shutdown.

    def __init__(self, repo, port):
        super().__init__(("127.0.0.1", port), Handler)
        self.repo, self.prefix = repo, f"/{secrets.token_urlsafe(16)}/"
        b = self.server_address[1]
        self.allowed_hosts = {f"127.0.0.1:{b}", f"localhost:{b}"} | ({"127.0.0.1", "localhost"} if b == 80 else set())
        self.allowed_origins = {f"http://{h}" for h in self.allowed_hosts}


class Handler(BaseHTTPRequestHandler):
    server_version, timeout = "devflow", 10

    def log_message(self, format, *args):
        pass

    def _send(self, status, body, headers=None):
        data = body.encode("utf-8")
        self.send_response(status)
        for k, v in {"Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(data)), **SEC_HDRS, **(headers or {})}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _route(self):
        if self.headers.get("Host", "") not in self.server.allowed_hosts:
            return self._send(HTTPStatus.FORBIDDEN, "forbidden")
        parts = urlsplit(self.path)
        if not parts.path.startswith(self.server.prefix):
            return self._send(HTTPStatus.NOT_FOUND, "not found")
        return parts.path[len(self.server.prefix) :], {k: v[0] for k, v in parse_qs(parts.query).items()}

    def do_GET(self):
        if (routed := self._route()) is None:
            return
        if routed[0] != "":
            return self._send(HTTPStatus.NOT_FOUND, "not found")
        try:
            with self.server.repo.edit(), TemporaryDirectory(dir=self.server.repo.data_dir) as tmp:
                packed = pack(self.server.repo.workflow_dir)
                unpack(packed, Path(tmp))
                page = _render_page(self.server.repo, Path(tmp), hashlib.sha256(packed).hexdigest(), routed[1])
        except (DevflowError, OSError):
            return self._send(HTTPStatus.SERVICE_UNAVAILABLE, "暂时无法读取流程。", {"Retry-After": "1"})
        self._send(HTTPStatus.OK, page)

    def do_POST(self):
        if (routed := self._route()) is None:
            return
        if (origin := self.headers.get("Origin")) is not None and origin not in self.server.allowed_origins:
            return self._send(HTTPStatus.FORBIDDEN, "forbidden")
        decl = self.headers.get("Content-Length") or "0"
        if not (decl.isascii() and decl.isdigit()):
            return self._send(HTTPStatus.BAD_REQUEST, "bad request")
        length = int(decl) if len(decl.lstrip("0")) <= len(str(MAX_BODY)) else MAX_BODY + 1
        if length > MAX_BODY:
            return self._send(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "too large")
        if len(body := self.rfile.read(length)) != length:
            return self._send(HTTPStatus.BAD_REQUEST, "incomplete request")
        action = routed[0]
        if action not in ("stage", "doc", "plugin", "route"):
            return self._send(HTTPStatus.NOT_FOUND, "not found")
        fields = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)
        form = {k: v[0] for k, v in fields.items()}
        sid = form.get("stage", "")
        try:
            with self.server.repo.edit():
                if form.get("revision") != hashlib.sha256(pack(self.server.repo.workflow_dir)).hexdigest():
                    raise DevflowError("页面打开之后，流程已在别处被修改。请刷新重试。")
                apply_edit(self.server.repo.workflow_dir, action, form, fields.get("stages", []))
                params = {"msg": save_workflow(self.server.repo)[0]}
        except DevflowError as err:
            params = {"error": str(err)}
        if action in ("doc", "plugin"):
            params = {"stage": sid, **params}
        anchor = "" if "error" in params or params.get("msg") == "invalid" else {"stage": f"#stage-{quote(sid)}", "route": "#routes"}.get(action, "#edit")
        self._send(HTTPStatus.SEE_OTHER, "", {"Location": f"{self.server.prefix}?{urlencode(params)}{anchor}"})


def _dispatch(repo, args):
    cmd = args.command
    if cmd == "init":
        if missing := [t for t in ("age", "age-keygen") if shutil.which(t) is None]:
            raise DevflowError(f"找不到 {'、'.join(missing)}。")
        if repo.tip() is not None or repo.workflow_dir.exists():
            raise DevflowError(f"分支或 {repo.workflow_dir} 已存在。")
        ok_g, hook, rsn = guard_install(repo)
        if not ok_g:
            raise DevflowError(f"推送保护未安装：{rsn}。")
        ident = args.identity.expanduser().resolve()
        pdir = next((p for p in ident.parents if p.is_dir()), ident)
        if any((d / ".git").exists() or ((d / "HEAD").exists() and (d / "objects").is_dir()) for d in ident.parents) or ident.is_relative_to(repo.common_dir) or run(["git", "rev-parse", "--git-dir"], pdir, check=False).returncode == 0:
            raise DevflowError(f"身份文件 {ident} 在仓库内。")
        created = not ident.exists()
        if created:
            ident.parent.mkdir(parents=True, exist_ok=True)
            run(["age-keygen", "-o", str(ident)], repo.top)
        repo.git("config", "--local", "devflow.identity", str(ident))
        repo.git("config", "--local", "devflow.recipient", run(["age-keygen", "-y", str(ident)], repo.top).decode().strip())
        tmp = Path(mkdtemp(dir=repo.data_dir))
        try:
            with ExitStack() as rb:
                prep, src = tmp / "workflow", ASSETS / "template"
                prep.mkdir()
                for p in sorted(src.rglob("*")):
                    dst = prep / p.relative_to(src)
                    dst.mkdir(exist_ok=True) if p.is_dir() else dst.write_bytes(p.read_bytes())
                prep.rename(repo.workflow_dir)
                rb.callback(repo.workflow_dir.rename, prep)
                st, found = save_workflow(repo)
                if st != "saved":
                    raise DevflowError("模板校验失败：" + "；".join(found))
                rb.pop_all()
        finally:
            _rm_quiet(tmp)
        print(f"已初始化 {BRANCH_NAME}\n工作副本：{repo.workflow_dir}\n入口：{repo.entry_file}\n身份文件：{ident}（{'新建' if created else '沿用'}，请备份勿入库）\n推送保护：已安装（{rsn or hook}）")
        return 0
    if cmd == "save":
        st, found = save_workflow(repo)
        if st == "invalid":
            print("未保存：\n" + "\n".join(f"- {p}" for p in found))
            return 1
        print(f"已刷新 {repo.entry_file}。" if st == "unchanged" else f"已保存至 {BRANCH_NAME}。")
        return 0
    if cmd == "load":
        keys, parent = repo.keys(), repo.tip()
        if parent is None:
            raise DevflowError("流程分支不存在。")
        if (commit := repo.tip(args.rev)) is None or repo.git_opt("merge-base", "--is-ancestor", commit, parent) is None:
            raise DevflowError(f"无效版本 {args.rev}。")
        packed, protect = repo.read_snap(commit, keys), not args.force and repo.workflow_dir.is_dir()
        prev = packed
        if commit != parent:
            try:
                prev = repo.read_snap(parent, keys)
            except DevflowError as err:
                if protect:
                    raise DevflowError("无法核对当前快照，请备份后用 load --force。") from err
                prev = None
        if protect:
            for p in repo.workflow_dir.rglob("*"):
                if p.name.startswith(".") or p.is_symlink() or not (p.is_file() or p.is_dir()):
                    raise DevflowError(f"{p} 不在快照中，先移出再 load。")
            if pack(repo.workflow_dir) != prev:
                raise DevflowError("工作副本有未保存修改，请 save 或加 --force。")
        st, found = _publish(repo, packed, keys, parent, prev, update_working=True)
        if st == "invalid":
            print("未通过校验：\n" + "\n".join(f"- {p}" for p in found))
            return 1
        print(f"已恢复 {args.rev}。")
        return 0
    if cmd == "status":
        lines = [f"仓库：{repo.top}"]
        if repo.tip() is None:
            lines.append("流程分支：不存在。")
            if (repo.data_dir / "pre-push-guard").exists() and not (gs := guard_state(repo))[0]:
                lines += ["问题：", f"- 推送保护未安装：{gs[2]}"]
            print("\n".join(lines))
            return 0
        keys, found = repo.keys(), problems(repo.workflow_dir) if repo.workflow_dir.is_dir() else []
        ip, saved = (None if keys[0].is_file() else f"身份文件 {keys[0]} 不存在。"), None
        if ip is None:
            try:
                saved = repo.read_snap(BRANCH, keys)
            except DevflowError as err:
                ip = f"无法解密：{err}"
        wc = " 不存在。" if not repo.workflow_dir.is_dir() else "，无法比较" if ip else "，有未保存的修改。" if pack(repo.workflow_dir) != saved else "，与流程分支一致"
        pub = repo.data_dir / "published" / hashlib.sha256(saved).hexdigest() if saved is not None else None
        e_ok = pub is not None and pub.is_dir() and pack(pub) == saved and repo.entry_file.is_file() and repo.entry_file.read_text(encoding="utf-8") == render_entry(pub, repo.workflow_dir, repo.entry_file, load_flow(pub))
        files = {repo.top / v: f"sync --file {shlex.quote(str(repo.top / v))}" for v in repo.cfg(CONFIG_KEY, all_values=True)}
        if repo.cfg(DEF_TARGETS) == "true":
            defs, blocked, _ = _repo_ptrs(repo)
            files.update(dict.fromkeys(defs, "sync"))
            found += [f"默认说明文件指向工作树以外或 Git 内部路径 {p}。" for p in blocked if p not in files]
        ok_g, hook, rsn = guard_state(repo)
        if not ok_g:
            found.append(f"推送保护未安装：{rsn}")
        if ip:
            found.append(ip)
        cnt, dt = repo.git("rev-list", "--count", BRANCH), repo.git("log", "-1", "--format=%cd", "--date=format-local:%Y-%m-%d %H:%M", BRANCH)
        lines += [
            f"流程分支：{BRANCH_NAME}，{cnt} 版，{dt}", f"工作副本：{repo.workflow_dir}{wc}",
            f"入口文件：{repo.entry_file}" + ("" if saved is None or e_ok else "，与流程目录不一致。"),
            *(f"指引块：{p}（{PTR_STATES[block_state(p)].format(command=r)}）" for p, r in files.items()),
            f"推送保护：已安装（{rsn or hook}）" if ok_g else f"推送保护：未安装。{rsn}",
            f"加密：age，身份文件 {keys[0]}", "问题：无" if not found else "问题：", *(f"- {p}" for p in found),
        ]
        print("\n".join(lines))
        return 0
    if cmd == "serve":
        if not repo.workflow_dir.is_dir():
            raise DevflowError(f"工作副本 {repo.workflow_dir} 不存在。")
        repo.keys()
        if not 0 <= args.port <= 65535:
            raise DevflowError("端口须在 0–65535。")
        try:
            srv = EditorServer(repo, args.port)
        except OSError as err:
            raise DevflowError(f"无法监听端口 {args.port}：{err}") from err
        print(f"devflow 界面：http://127.0.0.1:{srv.server_address[1]}{srv.prefix}\n按 Ctrl+C 停止。", flush=True)
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            srv.server_close()
        return 0
    if cmd == "guard":
        ok_g, hook, rsn = guard_install(repo)
        print(f"推送保护：已安装（{hook}）" if ok_g else f"推送保护：未安装。{rsn}")
        return 0 if ok_g else 1
    if cmd == "sync":
        for p, chg in pointer_sync(repo, args.file):
            print(f"{p}：{'已写入' if chg else '无变化'}。")
        return 0
    if cmd == "add-plugin":
        print(f"已添加：{add_plugin(repo.workflow_dir, args.stage, args.template)}")
        return 0
    ed = args.editor[1:] if args.editor[:1] == ["--"] else args.editor
    if not ed or not repo.workflow_dir.is_dir():
        raise DevflowError("缺少编辑命令或工作副本。")
    if code := subprocess.run(ed, cwd=repo.workflow_dir, check=False).returncode:
        raise DevflowError(f"编辑命令退出码 {code}。")
    args.command = "save"
    return _dispatch(repo, args)


def main(argv):
    if sys.version_info < MIN_PYTHON:
        print(f"devflow：需要 Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+。", file=sys.stderr)
        return 1
    p = argparse.ArgumentParser(prog="devflow")
    sub = p.add_subparsers(dest="command", required=True)
    for name, opts in [
        ("init", [(("--identity",), {"type": Path, "default": Path.home() / ".config/devflow/age-identity.txt"})]),
        ("status", []), ("save", []), ("guard", []),
        ("edit", [(("editor",), {"nargs": argparse.REMAINDER})]),
        ("add-plugin", [(("--stage",), {"required": True}), (("--template",), {"required": True})]),
        ("load", [(("--rev",), {"default": BRANCH_NAME}), (("--force",), {"action": "store_true"})]),
        ("serve", [(("--port",), {"type": int, "default": 0})]),
        ("sync", [(("--file",), {"type": Path, "default": None})]),
    ]:
        sp = sub.add_parser(name)
        for flags, kw in opts:
            sp.add_argument(*flags, **kw)
    args = p.parse_args(argv)
    try:
        repo = find_repo(Path.cwd())
        if args.command == "serve" or (args.command == "status" and not repo.data_dir.exists()):
            return _dispatch(repo, args)
        with repo.edit():
            return _dispatch(repo, args)
    except (DevflowError, OSError, UnicodeError) as err:
        print(f"devflow：{err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    if sys.platform != "win32":
        sys.stdout.reconfigure(errors="surrogateescape")
    sys.exit(main(sys.argv[1:]))
