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
STEP_SECONDS = 1.3
FADE = 0.12
NO_DEMO_FAILURE = "_none"
DEFAULT_DEMO_STAGE = "ci"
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
    "Referrer-Policy": "origin",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
}
NODE_STYLES = {
    "idle": "background-color: var(--card); border-color: var(--line); box-shadow: 0 0 0 0 transparent;",
    "active": "background-color: var(--accent-soft); border-color: var(--accent); box-shadow: 0 0 0 4px var(--accent-ring);",
    "failed": "background-color: var(--bad-soft); border-color: var(--bad); box-shadow: 0 0 0 4px var(--bad-ring);",
    "done": "background-color: var(--good-soft); border-color: var(--good); box-shadow: 0 0 0 0 transparent;",
}
EDGE_STYLES = {"idle": "color: var(--edge); opacity: 0.5;", "hot": "color: var(--bad); opacity: 1;"}
CAPTION_STYLES = {"hidden": "opacity: 0; transform: translateY(0.25rem);", "shown": "opacity: 1; transform: none;"}


def _options(items: list[tuple[str, str, bool]]) -> str:
    return "".join(
        f'<option value="{escape(value)}"{" selected" if chosen else ""}>{escape(label)}</option>'
        for value, label, chosen in items
    )


def _form(action: str, body: str, css_class: str = "block", element_id: str = "", **hidden: str) -> str:
    hidden_inputs = "".join(f'<input type="hidden" name="{key}" value="{escape(value)}">' for key, value in hidden.items())
    id_attr = f' id="{escape(element_id)}"' if element_id else ""
    return f'<form method="post" action="{action}" class="{css_class}"{id_attr}>{hidden_inputs}{body}</form>'


def _delete_control(label: str) -> str:
    return (
        f'<details class="confirm-delete"><summary>{label}</summary>'
        '<button type="submit" name="op" value="delete" class="danger">确认删除</button></details>'
    )


def _stage_checks(stages: list[dict[str, Any]], chosen: list[str]) -> str:
    chosen_set = set(chosen)
    boxes = []
    for stage in stages:
        checked = " checked" if stage["id"] in chosen_set else ""
        suffix = "" if stage["enabled"] else "（已停用）"
        boxes.append(
            f'<label class="check"><input type="checkbox" name="stages" value="{escape(stage["id"])}"{checked}> '
            f"{escape(stage['title'])}{suffix}</label>"
        )
    return f'<fieldset class="stage-checks"><legend>经过的环节</legend>{"".join(boxes)}</fieldset>'


def _keyframes(name: str, states: list[str], styles: dict[str, str]) -> str:
    width = 100 / len(states)
    stops: dict[str, list[str]] = {}
    for index, state in enumerate(states):
        start_pct = 0.0 if index == 0 else index * width + width * FADE
        end_pct = 100.0 if index == len(states) - 1 else (index + 1) * width - width * FADE
        stops.setdefault(state, []).extend([f"{start_pct:.3f}%", f"{end_pct:.3f}%"])
    frames = " ".join(f"{', '.join(points)} {{ {styles[state]} }}" for state, points in stops.items())
    return f"@keyframes {name} {{ {frames} }}"


def _compute_edges(active: list[dict[str, Any]], positions: dict[str, int]) -> list[tuple[int, int, int]]:
    raw_edges = [
        (index, positions[target["id"]])
        for index, stage in enumerate(active)
        if (target := workflow.failure_target(active, stage)) is not None
    ]
    edges: list[tuple[int, int, int]] = []
    for source, target in sorted(raw_edges, key=lambda pair: pair[0] - pair[1]):
        lane = next(
            candidate
            for candidate in range(1, len(edges) + 2)
            if not any(
                edge_lane == candidate and edge_target <= source and target <= edge_source
                for edge_source, edge_target, edge_lane in edges
            )
        )
        edges.append((source, target, lane))
    return edges


def _simulate_demo(
    active: list[dict[str, Any]],
    sequence: list[dict[str, Any]],
    positions: dict[str, int],
    demo: tuple[int, int, int] | None,
) -> tuple[list[tuple[str, dict[int, str], bool]], list[str]]:
    slots: list[tuple[str, dict[int, str], bool]] = []
    passed: set[int] = set()
    path_items: list[str] = []

    def enter(stage: dict[str, Any], caption: str, hot: bool = False) -> None:
        index = positions[stage["id"]]
        slots.append((caption, {index: "active"}, hot))
        passed.add(index)
        path_items.append(stage["title"])

    failing = active[demo[0]] if demo else None
    stop_index = sequence.index(failing) + 1 if failing else len(sequence)
    for stage in sequence[:stop_index]:
        enter(stage, f"进入「{stage['title']}」")
    if failing is not None:
        return_path = workflow.failure_return(active, sequence, failing)
        assert return_path is not None
        target, through = return_path
        slots.append((f"「{failing['title']}」未通过，回到「{target['title']}」", {demo[0]: "failed"}, True))
        path_items[-1] += "（未通过）"
        enter(target, f"在「{target['title']}」修正问题", hot=True)
        for stage in [*through, failing]:
            action = "重新进入" if positions[stage["id"]] in passed else "进入"
            enter(stage, f"{action}「{stage['title']}」")
        for stage in sequence[stop_index:]:
            enter(stage, f"进入「{stage['title']}」")
    slots.append(("流程完成", {index: "done" for index in sorted(passed)}, False))
    path_items.append("完成")
    return slots, path_items


def _preview_css(
    active_count: int,
    edges: list[tuple[int, int, int]],
    slots: list[tuple[str, dict[int, str], bool]],
    demo: tuple[int, int, int] | None,
) -> str:
    lanes = max((lane for _, _, lane in edges), default=0)
    cols = "minmax(0, 1fr)" + (f" repeat({lanes}, var(--lane))" if lanes else "")
    rules = [
        f".preview {{ --cycle: {len(slots) * STEP_SECONDS:.1f}s; }}",
        f".flow {{ grid-template-columns: {cols}; }}",
    ]
    for index in range(active_count):
        rules.append(f".flow .n{index} {{ grid-row: {index + 1}; animation-name: node{index}; }}")
        rules.append(_keyframes(f"node{index}", [slot[1].get(index, "idle") for slot in slots], NODE_STYLES))
    for edge_index, (source, target, lane) in enumerate(edges):
        rules.append(f".flow .e{edge_index} {{ grid-row: {target + 1} / {source + 2}; grid-column: 2 / span {lane}; }}")
    if demo is not None:
        rules.append(".flow .edge.demo { animation-name: demo-edge; }")
        rules.append(_keyframes("demo-edge", ["hot" if slot[2] else "idle" for slot in slots], EDGE_STYLES))
    for slot_index in range(len(slots)):
        rules.append(f".captions .c{slot_index} {{ animation-name: caption{slot_index}; }}")
        states = ["shown" if current == slot_index else "hidden" for current in range(len(slots))]
        rules.append(_keyframes(f"caption{slot_index}", states, CAPTION_STYLES))
    return "\n".join(rules)


def _preview_html(
    stages: list[dict[str, Any]],
    routes: list[dict[str, Any]],
    directory: Path,
    query: Mapping[str, str],
    selected_id: str | None,
) -> tuple[str, str]:
    active = [stage for stage in stages if stage["enabled"]]
    positions = {stage["id"]: index for index, stage in enumerate(active)}
    route = next((item for item in routes if item["id"] == query.get("route")), routes[0]) if routes else None
    sequence = [stage for stage in active if stage["id"] in set(route["stages"])] if route else active
    edges = _compute_edges(active, positions)
    choices = [edge for edge in edges if active[edge[0]] in sequence]
    # A choice left over from another task type falls back to the default demonstration.
    if query.get("fail") == NO_DEMO_FAILURE or not choices:
        demo = None
    else:
        demo = next(
            (edge for wanted in (query.get("fail"), DEFAULT_DEMO_STAGE) for edge in choices if active[edge[0]]["id"] == wanted),
            max(choices, key=lambda edge: edge[0]),
        )
    failures = [
        (NO_DEMO_FAILURE, "不演示失败", demo is None),
        *((active[edge[0]]["id"], f"「{active[edge[0]]['title']}」未通过", edge == demo) for edge in choices),
    ]
    route_field = ""
    if route:
        route_opts = _options([(item["id"], item["title"], item["id"] == route["id"]) for item in routes])
        route_field = f'<label class="field">任务类型<select name="route">{route_opts}</select></label>'
    keep_stage = f'<input type="hidden" name="stage" value="{escape(selected_id)}">' if selected_id else ""
    picker = (
        f'<form method="get" class="demo-picker">{route_field}'
        f'<label class="field">演示哪个环节未通过<select name="fail">{_options(failures)}</select></label>'
        f'{keep_stage}<button type="submit" class="secondary">播放</button></form>'
    )
    if not sequence:
        return picker + '<p class="hint">这类任务没有启用的环节。</p>', ""

    slots, path_items = _simulate_demo(active, sequence, positions, demo)
    parts = ['<div class="flow">']
    for index, stage in enumerate(active):
        tags = []
        if stage["confirm"]:
            tags.append('<span class="tag gate">完成后等待确认</span>')
        if plugin_count := len(workflow.plugins(directory, stage["id"])):
            tags.append(f'<span class="tag">插件 {plugin_count} 个</span>')
        if target := workflow.failure_target(active, stage):
            tags.append(f'<span class="tag back">未通过 ↩ {escape(target["title"])}</span>')
        summary = f'<p class="summary">{escape(stage["summary"])}</p>' if stage["summary"] else ""
        tag_html = f'<p class="tags">{"".join(tags)}</p>' if tags else ""
        skip_class = "" if stage in sequence else " skip"
        stage_href = quote(stage["id"])
        parts.append(
            f'<article class="node n{index}{skip_class}"><span class="step">{index + 1}</span>'
            f'<div class="node-body"><h3><a href="?stage={stage_href}#edit">{escape(stage["title"])}</a></h3>'
            f"{summary}{tag_html}</div></article>"
        )
    for edge_index, edge in enumerate(edges):
        demo_class = " demo" if edge == demo else ""
        edge_title = f"「{active[edge[0]]['title']}」未通过时回到「{active[edge[1]]['title']}」"
        parts.append(f'<div class="edge e{edge_index}{demo_class}" title="{escape(edge_title)}" aria-hidden="true"></div>')
    captions = "".join(f"<span class=c{index}>{escape(slot[0])}</span>" for index, slot in enumerate(slots))
    path_text = escape(" → ".join(path_items))
    parts.append(f'</div><p class="captions" aria-hidden="true">{captions}</p><p class="path">演示路径：{path_text}</p>')
    return picker + "".join(parts), _preview_css(len(active), edges, slots, demo)


def _settings_html(stages: list[dict[str, Any]], routes: list[dict[str, Any]], directory: Path, rev: str) -> str:
    parts = [
        (
            '<div class="side"><section class="panel" aria-labelledby="settings-title">'
            '<h2 id="settings-title">环节设置</h2>'
            '<p class="hint">取消“启用”即可去掉用不着的环节，说明和插件会保留，之后可以重新启用。点击环节名称编辑它的说明和插件。</p>'
        )
    ]
    for number, stage in enumerate(stages, 1):
        choices = [("", "不回退，在本环节内处理"), *((prev["id"], prev["title"]) for prev in stages[: number - 1] if prev["enabled"])]
        if stage["on_failure"] and stage["on_failure"] not in {value for value, _ in choices}:
            choices.append((stage["on_failure"], f"{stage['on_failure']}（无效：不在前面或已停用）"))
        current_target = stage["on_failure"] or ""
        fail_options = _options([(value, label, value == current_target) for value, label in choices])
        plugin_count = len(workflow.plugins(directory, stage["id"]))
        enabled_attr = " checked" if stage["enabled"] else ""
        confirm_attr = " checked" if stage["confirm"] else ""
        form_class = "stage-form" if stage["enabled"] else "stage-form off"
        parts.append(
            _form(
                "stage",
                f'<div class="stage-head"><span class="step">{number}</span>'
                f'<a class="stage-link" href="?stage={quote(stage["id"])}#edit">{escape(stage["title"])}</a>'
                f'<span class="muted">说明与插件（{plugin_count}）</span></div>'
                f'<div class="fields"><label class="field">名称<input type="text" name="title" value="{escape(stage["title"])}" required maxlength="40"></label>'
                f'<label class="field">未通过时回到<select name="on_failure">{fail_options}</select></label>'
                f'<label class="field wide">简介<input type="text" name="summary" value="{escape(stage["summary"])}" maxlength="160"></label>'
                f'<label class="check"><input type="checkbox" name="enabled"{enabled_attr}> 启用这个环节</label>'
                f'<label class="check"><input type="checkbox" name="confirm"{confirm_attr}> 完成后等待用户确认</label></div>'
                '<div class="actions"><button type="submit">应用</button></div>',
                form_class,
                f"stage-{stage['id']}",
                stage=stage["id"],
                revision=rev,
            )
        )
    parts.append(
        '</section><section class="panel" id="routes" aria-labelledby="routes-title">'
        '<h2 id="routes-title">任务类型</h2>'
        '<p class="hint">不同的任务可以只经过一部分环节，例如评审已有 PR 时跳过需求澄清和方案设计。'
        "新会话先判断任务属于哪一类，再只经过这类任务勾选的环节，顺序与环节设置一致。不设任务类型时，所有任务经过全部启用的环节。</p>"
    )
    for route in routes:
        parts.append(
            _form(
                "route",
                f'<div class="fields"><label class="field">名称<input type="text" name="title" value="{escape(route["title"])}" required maxlength="40"></label>'
                f'<label class="field wide">适用的请求<input type="text" name="summary" value="{escape(route["summary"])}" maxlength="160"></label></div>'
                f'{_stage_checks(stages, route["stages"])}'
                f'<div class="actions"><button type="submit" name="op" value="update">应用</button>{_delete_control("删除任务类型")}</div>',
                "stage-form",
                f"route-{route['id']}",
                route=route["id"],
                revision=rev,
            )
        )
    parts.append(
        _form(
            "route",
            '<div class="fields"><label class="field">新增任务类型：名称<input type="text" name="title" required maxlength="40" placeholder="例如 只改文档"></label>'
            '<label class="field wide">适用的请求<input type="text" name="summary" maxlength="160" placeholder="例如 修改 README 或 docs 下的文档"></label></div>'
            f"{_stage_checks(stages, [])}"
            '<div class="actions"><button type="submit" class="secondary">新增</button></div>',
            op="create",
            revision=rev,
        )
        + "</section></div>"
    )
    return "".join(parts)


def _editor_html(stage: dict[str, Any], directory: Path, rev: str) -> str:
    stage_id = stage["id"]
    doc_path = workflow.stage_doc(directory, stage_id)
    body = doc_path.read_text(encoding="utf-8") if doc_path.is_file() else ""
    parts = [
        (
            '<section class="panel" id="edit" aria-labelledby="edit-title"><p><a href="./">← 返回环节设置</a></p>'
            f'<h2 id="edit-title">「{escape(stage["title"])}」的说明与插件</h2>'
        ),
        _form(
            "doc",
            f'<label class="field">环节说明（Markdown）：进入本环节时 agent 先读这份说明'
            f'<textarea name="body" rows="16">{escape(body)}</textarea></label>'
            '<div class="actions"><button type="submit">保存说明</button></div>',
            stage=stage_id,
            revision=rev,
        ),
        (
            '<h3>插件</h3><p class="hint">插件是补充本环节做法的 Markdown 文件，例如远程编译机的连接方式、本环节要调用的技能。'
            "进入本环节时，agent 会读完这里的每个插件；插件与环节说明冲突时，以插件为准。模板中的 {{…}} 是待填写的内容，全部填完之前，对流程的任何修改都不会生效。</p>"
        ),
    ]
    for name, path, title in workflow.plugins(directory, stage_id):
        plugin_text = escape(path.read_text(encoding="utf-8"))
        parts.append(
            _form(
                "plugin",
                f'<h4>{escape(title)} <code>{escape(name)}</code></h4>'
                f'<textarea name="body" rows="12" aria-label="{escape(title)}">{plugin_text}</textarea>'
                f'<div class="actions"><button type="submit" name="op" value="update">保存插件</button>{_delete_control("删除插件")}</div>',
                "plugin",
                stage=stage_id,
                revision=rev,
                name=name,
            )
        )
    if templates := workflow.plugin_templates(stage_id):
        groups = [
            ("适合本环节", [template for template in templates if template[3]]),
            ("其他环节的模板", [template for template in templates if not template[3]]),
        ]
        optgroups = "".join(
            f'<optgroup label="{label}">'
            + "".join(f'<option value="{escape(key)}">{escape(title)}（{escape(key)}）</option>' for key, title, _, _ in items)
            + "</optgroup>"
            for label, items in groups
            if items
        )
        parts.append(
            _form(
                "plugin",
                f'<label class="field">从模板添加插件<select name="template">{optgroups}</select></label>'
                '<div class="actions"><button type="submit" class="secondary">添加</button></div>',
                stage=stage_id,
                revision=rev,
                op="template",
            )
        )
    parts.append(
        _form(
            "plugin",
            '<label class="field">新建空白插件：文件名（字母、数字、汉字、连字符或下划线）'
            '<input type="text" name="name" required maxlength="48" placeholder="例如 remote-build"></label>'
            '<label class="field">内容（第一行“# 标题”作为插件名称）<textarea name="body" rows="6"># 插件标题\n\n</textarea></label>'
            '<div class="actions"><button type="submit" class="secondary">新建插件</button></div>',
            stage=stage_id,
            revision=rev,
            op="create",
        )
        + "</section>"
    )
    return "".join(parts)


def _render_page(repo: Repo, directory: Path, rev: str, query: Mapping[str, str]) -> str:
    try:
        stages, routes = workflow.load_flow(directory)
    except DevflowError:
        stages, routes = [], []
    found_problems = workflow.problems(directory)
    hist = storage.history(repo)
    guard_ok, _, guard_reason = guard.state(repo)
    selected_id = query.get("stage")
    preview_html, preview_css = _preview_html(stages, routes, directory, query, selected_id)

    notices = []
    msg_key = query.get("msg")
    if msg_key in MESSAGES and not (msg_key == "invalid" and not found_problems):
        css_class, message_text = MESSAGES[msg_key]
        notices.append(f'<p class="flash {css_class}" role="status">{escape(message_text)}</p>')
    if error_text := query.get("error"):
        notices.append(f'<p class="flash warn" role="alert">{escape(error_text)}</p>')
    if not guard_ok:
        notices.append(f'<p class="flash warn" role="alert">推送保护：{escape(guard_reason or "")}</p>')
    if found_problems:
        items_html = "".join(f"<li>{escape(problem)}</li>" for problem in found_problems)
        notices.append(f'<div class="problems" role="alert"><strong>以下问题修正之前，修改不会生效：</strong><ul>{items_html}</ul></div>')

    selected = next((stage for stage in stages if stage["id"] == selected_id), None)
    side = _editor_html(selected, directory, rev) if selected else _settings_html(stages, routes, directory, rev)
    saved = "尚未保存" if hist is None else f"共 {hist[0]} 个版本，最近保存于 {escape(hist[1])}"
    css = (ASSETS / "page.css").read_text(encoding="utf-8")
    notices_html = f'<div class="notices">{"".join(notices)}</div>' if notices else ""
    guard_note = "推送保护已安装，推送该分支会被拒绝。" if guard_ok else ""
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>开发流程 · devflow</title><style>{css}\n{preview_css}</style></head><body>"
        f'<header class="top"><h1>开发流程</h1><p class="meta">仓库 <code>{escape(str(repo.top))}</code> · 本地分支 <code>{BRANCH_NAME}</code> · {saved}</p>'
        f'<p class="meta">点击“应用”或“保存”后，通过校验的修改会加密提交到本地分支，并更新 agent 读取的入口文件。{guard_note}</p></header>'
        f'{notices_html}<main class="layout"><section class="panel preview" aria-labelledby="preview-title">'
        f'<h2 id="preview-title">流程预览</h2>{preview_html}</section>{side}</main></body></html>'
    )


class EditorServer(ThreadingHTTPServer):
    # Shutdown must wait for a save between the Git ref update and entry publication.
    daemon_threads = False

    def __init__(self, repo: Repo, port: int, save_fn: Callable[[Repo], tuple[str, list[str]]]):
        super().__init__(("127.0.0.1", port), Handler)
        self.repo = repo
        self.save_fn = save_fn
        # The secret path keeps other local users and cross-site form posts out.
        self.prefix = f"/{secrets.token_urlsafe(16)}/"
        bound = self.server_address[1]
        # Checking Host defeats DNS rebinding, which would otherwise reach 127.0.0.1 from a web page.
        self.allowed_hosts = {f"127.0.0.1:{bound}", f"localhost:{bound}"} | ({"127.0.0.1", "localhost"} if bound == 80 else set())
        self.allowed_origins = {f"http://{host}" for host in self.allowed_hosts}


class Handler(BaseHTTPRequestHandler):
    server: EditorServer
    server_version = "devflow"
    timeout = 10

    def log_message(self, format: str, *args: object) -> None:
        pass

    def _send(self, status: HTTPStatus, body: str, headers: dict[str, str] | None = None) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        all_headers = {
            "Content-Type": "text/html; charset=utf-8",
            "Content-Length": str(len(data)),
            **SECURITY_HEADERS,
            **(headers or {}),
        }
        for key, value in all_headers.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def _route(self) -> tuple[str, dict[str, str]] | None:
        if self.headers.get("Host", "") not in self.server.allowed_hosts:
            self._send(HTTPStatus.FORBIDDEN, "forbidden")
            return None
        parts = urlsplit(self.path)
        if not parts.path.startswith(self.server.prefix):
            self._send(HTTPStatus.NOT_FOUND, "not found")
            return None
        subpath = parts.path[len(self.server.prefix) :]
        query = {key: values[0] for key, values in parse_qs(parts.query).items()}
        return subpath, query

    def do_GET(self) -> None:
        routed = self._route()
        if routed is None:
            return
        subpath, query = routed
        if subpath != "":
            self._send(HTTPStatus.NOT_FOUND, "not found")
            return
        try:
            repo = self.server.repo
            with repo.edit(), TemporaryDirectory(dir=repo.data_dir) as tmp:
                # Direct file edits do not take the lock. Render the same bytes that identify the form.
                packed = storage.pack(repo.workflow_dir)
                storage.unpack(packed, Path(tmp))
                page = _render_page(repo, Path(tmp), storage.fingerprint(packed), query)
        except (DevflowError, OSError):
            self._send(HTTPStatus.SERVICE_UNAVAILABLE, "暂时无法读取流程，请稍后刷新。", {"Retry-After": "1"})
            return
        self._send(HTTPStatus.OK, page)

    def do_POST(self) -> None:
        routed = self._route()
        if routed is None:
            return
        action = routed[0]
        origin = self.headers.get("Origin")
        if origin is not None and origin not in self.server.allowed_origins:
            self._send(HTTPStatus.FORBIDDEN, "forbidden")
            return
        declared = self.headers.get("Content-Length") or "0"
        if not (declared.isascii() and declared.isdigit()):
            self._send(HTTPStatus.BAD_REQUEST, "bad request")
            return
        length = int(declared) if len(declared.lstrip("0")) <= len(str(MAX_BODY)) else MAX_BODY + 1
        if length > MAX_BODY:
            self._send(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "too large")
            return
        body = self.rfile.read(length)
        if len(body) != length:
            self._send(HTTPStatus.BAD_REQUEST, "incomplete request")
            return
        if action not in ("stage", "doc", "plugin", "route"):
            self._send(HTTPStatus.NOT_FOUND, "not found")
            return
        fields = parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True)
        form = {key: values[0] for key, values in fields.items()}
        stage_id = form.get("stage", "")
        try:
            repo = self.server.repo
            with repo.edit():
                if form.get("revision") != storage.fingerprint(storage.pack(repo.workflow_dir)):
                    raise DevflowError(STALE_PAGE)
                workflow.apply_edit(repo.workflow_dir, action, form, fields.get("stages", []))
                params = {"msg": self.server.save_fn(repo)[0]}
        except (DevflowError, OSError) as error:
            params = {"error": str(error)}
        if action in ("doc", "plugin"):
            params = {"stage": stage_id, **params}
        # Errors and validation problems render at the top of the page; an anchor would scroll them out of view.
        if "error" in params or params.get("msg") == "invalid":
            anchor = ""
        else:
            anchor = {"stage": f"#stage-{quote(stage_id)}", "route": "#routes"}.get(action, "#edit")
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
