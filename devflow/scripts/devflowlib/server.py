from __future__ import annotations

import secrets
from collections.abc import Callable, Mapping
from html import escape
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from . import guard, storage, workflow
from .storage import ASSETS, BRANCH_NAME, DevflowError, Repo

MAX_BODY = 1024 * 1024
STEP_SECONDS, FADE, NO_DEMO_FAILURE, DEFAULT_DEMO_STAGE = 1.3, 0.12, "_none", "ci"
STALE_PAGE = "页面打开之后，流程已在别处被修改，例如在聊天中让 agent 修改。本次提交没有生效，页面已显示最新内容，请重新操作。"
MESSAGES = {
    "saved": ("ok", "已保存：修改已加密提交到本地分支，入口文件已更新。"),
    "unchanged": ("ok", "内容没有变化。"),
    "invalid": ("warn", "修改已写入工作副本，但还没有生效。修正下方的问题后再保存一次。"),
}
# The page must stay usable with JavaScript disabled, so the policy forbids scripts outright.
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
    # no-referrer makes native form POSTs send Origin: null; origin keeps the path token private.
    "Referrer-Policy": "origin", "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
}
NODE_STYLES = {
    "idle": "background-color: var(--card); border-color: var(--line); box-shadow: 0 0 0 0 transparent;",
    "active": "background-color: var(--accent-soft); border-color: var(--accent); box-shadow: 0 0 0 4px var(--accent-ring);",
    "failed": "background-color: var(--bad-soft); border-color: var(--bad); box-shadow: 0 0 0 4px var(--bad-ring);",
    "done": "background-color: var(--good-soft); border-color: var(--good); box-shadow: 0 0 0 0 transparent;",
}
EDGE_STYLES = {"idle": "color: var(--edge); opacity: 0.5;", "hot": "color: var(--bad); opacity: 1;"}
CAPTION_STYLES = {"hidden": "opacity: 0; transform: translateY(0.25rem);", "shown": "opacity: 1; transform: none;"}


def _opts(items: list[tuple[str, str, bool]]) -> str:
    return "".join(f'<option value="{escape(v)}"{" selected" if c else ""}>{escape(t)}</option>' for v, t, c in items)


def _form(action: str, body: str, cls: str = "block", id_: str = "", **hidden: str) -> str:
    h = "".join(f'<input type="hidden" name="{k}" value="{escape(v)}">' for k, v in hidden.items())
    return f'<form method="post" action="{action}" class="{cls}"{f""" id="{escape(id_)}" """.rstrip() if id_ else ""}>{h}{body}</form>'


def _delete(label: str) -> str:
    return f'<details class="confirm-delete"><summary>{label}</summary><button type="submit" name="op" value="delete" class="danger">确认删除</button></details>'


def _stage_checks(stages: list[dict[str, Any]], chosen: list[str]) -> str:
    boxes = "".join(f'<label class="check"><input type="checkbox" name="stages" value="{escape(s["id"])}"{" checked" if s["id"] in chosen else ""}> {escape(s["title"])}{"" if s["enabled"] else "（已停用）"}</label>' for s in stages)
    return f'<fieldset class="stage-checks"><legend>经过的环节</legend>{boxes}</fieldset>'


def _keyframes(name: str, states: list[str], styles: dict[str, str]) -> str:
    w, stops = 100 / len(states), {}
    for i, state in enumerate(states):
        stops.setdefault(state, []).extend([f"{0.0 if i == 0 else i * w + w * FADE:.3f}%", f"{100.0 if i == len(states) - 1 else (i + 1) * w - w * FADE:.3f}%"])
    return f"@keyframes {name} {{ " + " ".join(f"{', '.join(pts)} {{ {styles[s]} }}" for s, pts in stops.items()) + " }"


def _preview_html(
    stages: list[dict[str, Any]], routes: list[dict[str, Any]], directory: Path, query: Mapping[str, str], selected_id: str | None
) -> tuple[str, str]:
    active = [s for s in stages if s["enabled"]]
    route = next((r for r in routes if r["id"] == query.get("route")), routes[0]) if routes else None
    sequence = [s for s in active if s["id"] in set(route["stages"])] if route else active
    edges: list[tuple[int, int, int]] = []
    for src, dst in sorted([(i, active.index(t)) for i, s in enumerate(active) if (t := workflow.failure_target(active, s)) is not None], key=lambda p: p[0] - p[1]):
        lane = next(l for l in range(1, len(edges) + 2) if not any(el == l and et <= src and dst <= es for es, et, el in edges))
        edges.append((src, dst, lane))
    choices = [e for e in edges if active[e[0]] in sequence]
    # A choice left over from another task type falls back to the default demonstration.
    if query.get("fail") == NO_DEMO_FAILURE or not choices:
        demo = None
    else:
        demo = next((e for w in (query.get("fail"), DEFAULT_DEMO_STAGE) for e in choices if active[e[0]]["id"] == w), max(choices, key=lambda e: e[0]))
    failures = [(NO_DEMO_FAILURE, "不演示失败", demo is None), *((active[e[0]]["id"], f"「{active[e[0]]['title']}」未通过", e == demo) for e in choices)]
    route_field = f'<label class="field">任务类型<select name="route">{_opts([(r["id"], r["title"], r["id"] == route["id"]) for r in routes])}</select></label>' if route else ""
    keep = f'<input type="hidden" name="stage" value="{escape(selected_id)}">' if selected_id else ""
    picker = f'<form method="get" class="demo-picker">{route_field}<label class="field">演示哪个环节未通过<select name="fail">{_opts(failures)}</select></label>{keep}<button type="submit" class="secondary">播放</button></form>'
    if not sequence:
        return picker + '<p class="hint">这类任务没有启用的环节。</p>', ""

    slots: list[tuple[str, str | None, dict[int, str], bool]] = []
    passed: set[int] = set()

    def enter(stage: dict[str, Any], caption: str, hot: bool = False) -> None:
        idx = active.index(stage)
        slots.append((caption, stage["title"], {idx: "active"}, hot))
        passed.add(idx)

    failing = active[demo[0]] if demo else None
    stop = sequence.index(failing) + 1 if failing else len(sequence)
    for stage in sequence[:stop]:
        enter(stage, f"进入「{stage['title']}」")
    if failing is not None:
        target, through = workflow.failure_return(active, sequence, failing)
        slots.append((f"「{failing['title']}」未通过，回到「{target['title']}」", None, {demo[0]: "failed"}, True))
        enter(target, f"在「{target['title']}」修正问题", hot=True)
        for stage in [*through, failing]:
            enter(stage, f"{'重新进入' if active.index(stage) in passed else '进入'}「{stage['title']}」")
        for stage in sequence[stop:]:
            enter(stage, f"进入「{stage['title']}」")
    slots.append(("流程完成", "完成", {idx: "done" for idx in sorted(passed)}, False))

    parts = ['<div class="flow">']
    for i, s in enumerate(active):
        tags = (
            (['<span class="tag gate">完成后等待确认</span>'] if s["confirm"] else [])
            + ([f'<span class="tag">插件 {c} 个</span>'] if (c := len(workflow.plugins(directory, s["id"]))) else [])
            + ([f'<span class="tag back">未通过 ↩ {escape(t["title"])}</span>'] if (t := workflow.failure_target(active, s)) else [])
        )
        summary = f'<p class="summary">{escape(s["summary"])}</p>' if s["summary"] else ""
        tag_html = f'<p class="tags">{"".join(tags)}</p>' if tags else ""
        parts.append(f'<article class="node n{i}{"" if s in sequence else " skip"}"><span class="step">{i + 1}</span><div class="node-body"><h3><a href="?stage={quote(s["id"])}#edit">{escape(s["title"])}</a></h3>{summary}{tag_html}</div></article>')
    parts += [f'<div class="edge e{n}{" demo" if e == demo else ""}" title="{escape(f"「{active[e[0]]["title"]}」未通过时回到「{active[e[1]]["title"]}」")}" aria-hidden="true"></div>' for n, e in enumerate(edges)]
    parts.append(f'</div><p class="captions" aria-hidden="true">{"".join(f"<span class=c{n}>{escape(s[0])}</span>" for n, s in enumerate(slots))}</p>')
    path_items: list[str] = []
    for _, label, _, _ in slots:
        if label is None:
            path_items[-1] += "（未通过）"
        else:
            path_items.append(label)
    parts.append(f'<p class="path">演示路径：{escape(" → ".join(path_items))}</p>')

    lanes = max((e[2] for e in edges), default=0)
    cols = "minmax(0, 1fr)" + (f" repeat({lanes}, var(--lane))" if lanes else "")
    rules = [f".preview {{ --cycle: {len(slots) * STEP_SECONDS:.1f}s; }}", f".flow {{ grid-template-columns: {cols}; }}"]
    for i in range(len(active)):
        rules += [f".flow .n{i} {{ grid-row: {i + 1}; animation-name: node{i}; }}", _keyframes(f"node{i}", [s[2].get(i, "idle") for s in slots], NODE_STYLES)]
    rules += [f".flow .e{n} {{ grid-row: {t + 1} / {s + 2}; grid-column: 2 / span {l}; }}" for n, (s, t, l) in enumerate(edges)]
    if demo is not None:
        rules += [".flow .edge.demo { animation-name: demo-edge; }", _keyframes("demo-edge", ["hot" if s[3] else "idle" for s in slots], EDGE_STYLES)]
    for n in range(len(slots)):
        rules += [f".captions .c{n} {{ animation-name: caption{n}; }}", _keyframes(f"caption{n}", ["shown" if j == n else "hidden" for j in range(len(slots))], CAPTION_STYLES)]
    return picker + "".join(parts), "\n".join(rules)


def _settings_html(stages: list[dict[str, Any]], routes: list[dict[str, Any]], directory: Path, rev: str) -> str:
    parts = ['<div class="side"><section class="panel" aria-labelledby="settings-title"><h2 id="settings-title">环节设置</h2><p class="hint">取消“启用”即可去掉用不着的环节，说明和插件会保留，之后可以重新启用。点击环节名称编辑它的说明和插件。</p>']
    for num, s in enumerate(stages, 1):
        choices = [("", "不回退，在本环节内处理"), *((x["id"], x["title"]) for x in stages[: num - 1] if x["enabled"])]
        if s["on_failure"] and s["on_failure"] not in {v for v, _ in choices}:
            choices.append((s["on_failure"], f"{s['on_failure']}（无效：不在前面或已停用）"))
        cur = s["on_failure"] or ""
        opts = _opts([(v, t, v == cur) for v, t in choices])
        parts.append(_form(
            "stage",
            f'<div class="stage-head"><span class="step">{num}</span><a class="stage-link" href="?stage={quote(s["id"])}#edit">{escape(s["title"])}</a><span class="muted">说明与插件（{len(workflow.plugins(directory, s["id"]))}）</span></div>'
            f'<div class="fields"><label class="field">名称<input type="text" name="title" value="{escape(s["title"])}" required maxlength="40"></label>'
            f'<label class="field">未通过时回到<select name="on_failure">{opts}</select></label>'
            f'<label class="field wide">简介<input type="text" name="summary" value="{escape(s["summary"])}" maxlength="160"></label>'
            f'<label class="check"><input type="checkbox" name="enabled"{" checked" if s["enabled"] else ""}> 启用这个环节</label>'
            f'<label class="check"><input type="checkbox" name="confirm"{" checked" if s["confirm"] else ""}> 完成后等待用户确认</label></div>'
            '<div class="actions"><button type="submit">应用</button></div>',
            f'stage-form{"" if s["enabled"] else " off"}', f'stage-{s["id"]}', stage=s["id"], revision=rev,
        ))
    parts.append('</section><section class="panel" id="routes" aria-labelledby="routes-title"><h2 id="routes-title">任务类型</h2><p class="hint">不同的任务可以只经过一部分环节，例如评审已有 PR 时跳过需求澄清和方案设计。新会话先判断任务属于哪一类，再只经过这类任务勾选的环节，顺序与环节设置一致。不设任务类型时，所有任务经过全部启用的环节。</p>')
    for r in routes:
        parts.append(_form(
            "route",
            f'<div class="fields"><label class="field">名称<input type="text" name="title" value="{escape(r["title"])}" required maxlength="40"></label>'
            f'<label class="field wide">适用的请求<input type="text" name="summary" value="{escape(r["summary"])}" maxlength="160"></label></div>'
            f'{_stage_checks(stages, r["stages"])}<div class="actions"><button type="submit" name="op" value="update">应用</button>{_delete("删除任务类型")}</div>',
            "stage-form", f'route-{r["id"]}', route=r["id"], revision=rev,
        ))
    parts.append(_form(
        "route",
        '<div class="fields"><label class="field">新增任务类型：名称<input type="text" name="title" required maxlength="40" placeholder="例如 只改文档"></label>'
        '<label class="field wide">适用的请求<input type="text" name="summary" maxlength="160" placeholder="例如 修改 README 或 docs 下的文档"></label></div>'
        f'{_stage_checks(stages, [])}<div class="actions"><button type="submit" class="secondary">新增</button></div>',
        op="create", revision=rev,
    ) + "</section></div>")
    return "".join(parts)


def _editor_html(stage: dict[str, Any], directory: Path, rev: str) -> str:
    doc, sid = workflow.stage_doc(directory, stage["id"]), stage["id"]
    body = doc.read_text(encoding="utf-8") if doc.is_file() else ""
    parts = [
        f'<section class="panel" id="edit" aria-labelledby="edit-title"><p><a href="./">← 返回环节设置</a></p><h2 id="edit-title">「{escape(stage["title"])}」的说明与插件</h2>',
        _form("doc", f'<label class="field">环节说明（Markdown）：进入本环节时 agent 先读这份说明<textarea name="body" rows="16">{escape(body)}</textarea></label><div class="actions"><button type="submit">保存说明</button></div>', stage=sid, revision=rev),
        '<h3>插件</h3><p class="hint">插件是补充本环节做法的 Markdown 文件，例如远程编译机的连接方式、本环节要调用的技能。进入本环节时，agent 会读完这里的每个插件；插件与环节说明冲突时，以插件为准。模板中的 {{…}} 是待填写的内容，全部填完之前，对流程的任何修改都不会生效。</p>',
    ]
    for name, path, title in workflow.plugins(directory, sid):
        parts.append(_form(
            "plugin",
            f'<h4>{escape(title)} <code>{escape(name)}</code></h4><textarea name="body" rows="12" aria-label="{escape(title)}">{escape(path.read_text(encoding="utf-8"))}</textarea>'
            f'<div class="actions"><button type="submit" name="op" value="update">保存插件</button>{_delete("删除插件")}</div>',
            "plugin", stage=sid, revision=rev, name=name,
        ))
    if tmpls := workflow.plugin_templates(sid):
        groups = [("适合本环节", [t for t in tmpls if t[3]]), ("其他环节的模板", [t for t in tmpls if not t[3]])]
        opts = "".join(f'<optgroup label="{lbl}">' + "".join(f'<option value="{escape(k)}">{escape(title)}（{escape(k)}）</option>' for k, title, _, _ in items) + "</optgroup>" for lbl, items in groups if items)
        parts.append(_form("plugin", f'<label class="field">从模板添加插件<select name="template">{opts}</select></label><div class="actions"><button type="submit" class="secondary">添加</button></div>', stage=sid, revision=rev, op="template"))
    parts.append(_form(
        "plugin",
        '<label class="field">新建空白插件：文件名（字母、数字、汉字、连字符或下划线）<input type="text" name="name" required maxlength="48" placeholder="例如 remote-build"></label>'
        '<label class="field">内容（第一行“# 标题”作为插件名称）<textarea name="body" rows="6"># 插件标题\n\n</textarea></label>'
        '<div class="actions"><button type="submit" class="secondary">新建插件</button></div>',
        stage=sid, revision=rev, op="create",
    ) + "</section>")
    return "".join(parts)


def _render_page(repo: Repo, directory: Path, rev: str, query: Mapping[str, str]) -> str:
    try:
        stages, routes = workflow.load_flow(directory)
    except DevflowError:
        stages, routes = [], []
    problems, hist, (g_ok, _, g_reason), selected_id = workflow.problems(directory), storage.history(repo), guard.state(repo), query.get("stage")
    preview_html, preview_css = _preview_html(stages, routes, directory, query, selected_id)
    msg, err = query.get("msg"), query.get("error")
    notices = (
        ([f'<p class="flash {MESSAGES[msg][0]}" role="status">{escape(MESSAGES[msg][1])}</p>'] if msg in MESSAGES and not (msg == "invalid" and not problems) else [])
        + ([f'<p class="flash warn" role="alert">{escape(err)}</p>'] if err else [])
        + ([f'<p class="flash warn" role="alert">推送保护：{escape(g_reason or "")}</p>'] if not g_ok else [])
        + ([f'<div class="problems" role="alert"><strong>以下问题修正之前，修改不会生效：</strong><ul>{"".join(f"<li>{escape(p)}</li>" for p in problems)}</ul></div>'] if problems else [])
    )
    selected = next((s for s in stages if s["id"] == selected_id), None)
    side = _editor_html(selected, directory, rev) if selected else _settings_html(stages, routes, directory, rev)
    saved = "尚未保存" if hist is None else f"共 {hist[0]} 个版本，最近保存于 {escape(hist[1])}"
    css = (ASSETS / "page.css").read_text(encoding="utf-8")
    return (
        f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>开发流程 · devflow</title><style>{css}\n{preview_css}</style></head><body>'
        f'<header class="top"><h1>开发流程</h1><p class="meta">仓库 <code>{escape(str(repo.top))}</code> · 本地分支 <code>{BRANCH_NAME}</code> · {saved}</p>'
        f'<p class="meta">点击“应用”或“保存”后，通过校验的修改会加密提交到本地分支，并更新 agent 读取的入口文件。{"推送保护已安装，推送该分支会被拒绝。" if g_ok else ""}</p></header>'
        f'{f"""<div class="notices">{"".join(notices)}</div>""" if notices else ""}'
        f'<main class="layout"><section class="panel preview" aria-labelledby="preview-title"><h2 id="preview-title">流程预览</h2>{preview_html}</section>{side}</main></body></html>'
    )


class EditorServer(ThreadingHTTPServer):
    # Shutdown must wait for a save between the Git ref update and entry publication.
    daemon_threads = False

    def __init__(self, repo: Repo, port: int, save_fn: Callable[[Repo], tuple[str, list[str]]]):
        super().__init__(("127.0.0.1", port), Handler)
        self.repo, self.save_fn = repo, save_fn
        # The secret path keeps other local users and cross-site form posts out.
        self.prefix = f"/{secrets.token_urlsafe(16)}/"
        bound = self.server_address[1]
        # Checking Host defeats DNS rebinding, which would otherwise reach 127.0.0.1 from a web page.
        self.allowed_hosts = {f"127.0.0.1:{bound}", f"localhost:{bound}"} | ({"127.0.0.1", "localhost"} if bound == 80 else set())
        self.allowed_origins = {f"http://{host}" for host in self.allowed_hosts}


class Handler(BaseHTTPRequestHandler):
    server: EditorServer
    server_version, timeout = "devflow", 10

    def log_message(self, format: str, *args: object) -> None:
        pass

    def _send(self, status: HTTPStatus, body: str, headers: dict[str, str] | None = None) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        for k, v in {"Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(data)), **SECURITY_HEADERS, **(headers or {})}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _route(self) -> tuple[str, dict[str, str]] | None:
        if self.headers.get("Host", "") not in self.server.allowed_hosts:
            return self._send(HTTPStatus.FORBIDDEN, "forbidden")
        parts = urlsplit(self.path)
        if not parts.path.startswith(self.server.prefix):
            return self._send(HTTPStatus.NOT_FOUND, "not found")
        return parts.path[len(self.server.prefix):], {k: v[0] for k, v in parse_qs(parts.query).items()}

    def do_GET(self) -> None:
        if (routed := self._route()) is None:
            return
        if routed[0] != "":
            return self._send(HTTPStatus.NOT_FOUND, "not found")
        try:
            repo = self.server.repo
            with repo.edit(), TemporaryDirectory(dir=repo.data_dir) as tmp:
                # Direct file edits do not take the lock. Render the same bytes that identify the form.
                packed = storage.pack(repo.workflow_dir)
                storage.unpack(packed, Path(tmp))
                page = _render_page(repo, Path(tmp), storage.fingerprint(packed), routed[1])
        except (DevflowError, OSError):
            return self._send(HTTPStatus.SERVICE_UNAVAILABLE, "暂时无法读取流程，请稍后刷新。", {"Retry-After": "1"})
        self._send(HTTPStatus.OK, page)

    def do_POST(self) -> None:
        if (routed := self._route()) is None:
            return
        action = routed[0]
        if (origin := self.headers.get("Origin")) is not None and origin not in self.server.allowed_origins:
            return self._send(HTTPStatus.FORBIDDEN, "forbidden")
        declared = self.headers.get("Content-Length") or "0"
        if not (declared.isascii() and declared.isdigit()):
            return self._send(HTTPStatus.BAD_REQUEST, "bad request")
        length = int(declared) if len(declared.lstrip("0")) <= len(str(MAX_BODY)) else MAX_BODY + 1
        if length > MAX_BODY:
            return self._send(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "too large")
        if len(body := self.rfile.read(length)) != length:
            return self._send(HTTPStatus.BAD_REQUEST, "incomplete request")
        if action not in ("stage", "doc", "plugin", "route"):
            return self._send(HTTPStatus.NOT_FOUND, "not found")
        fields = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)
        form = {k: v[0] for k, v in fields.items()}
        stage_id = form.get("stage", "")
        try:
            repo = self.server.repo
            with repo.edit():
                if form.get("revision") != storage.fingerprint(storage.pack(repo.workflow_dir)):
                    raise DevflowError(STALE_PAGE)
                workflow.apply_edit(repo.workflow_dir, action, form, fields.get("stages", []))
                params = {"msg": self.server.save_fn(repo)[0]}
        except DevflowError as error:
            params = {"error": str(error)}
        if action in ("doc", "plugin"):
            params = {"stage": stage_id, **params}
        # Errors and validation problems render at the top of the page; an anchor would scroll them out of view.
        anchor = "" if "error" in params or params.get("msg") == "invalid" else {"stage": f"#stage-{quote(stage_id)}", "route": "#routes"}.get(action, "#edit")
        self._send(HTTPStatus.SEE_OTHER, "", {"Location": f"{self.server.prefix}?{urlencode(params)}{anchor}"})


def serve(repo: Repo, port: int, save_fn: Callable[[Repo], tuple[str, list[str]]]) -> None:
    if not repo.workflow_dir.is_dir():
        raise DevflowError(f"工作副本 {repo.workflow_dir} 不存在。先运行 init 或 load。")
    storage.read_keys(repo)
    if not 0 <= port <= 65535:
        raise DevflowError("端口必须在 0 到 65535 之间；0 表示自动分配。")
    try:
        server = EditorServer(repo, port, save_fn)
    except OSError as error:
        raise DevflowError(f"无法监听本机端口 {port}：{error}") from error
    print(f"devflow 界面：http://127.0.0.1:{server.server_address[1]}{server.prefix}\n按 Ctrl+C 停止。", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
