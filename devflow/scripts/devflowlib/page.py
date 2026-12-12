from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from html import escape
from urllib.parse import quote
from pathlib import Path

from .gitrepo import BRANCH_NAME
from .guard import GuardState
from .preview import render_preview
from .skillfiles import ASSETS
from .store import History
from .templates import plugin_templates
from .workflow import Flow, Route, Stage, plugins, stage_doc

MESSAGES = {
    "saved": ("ok", "已保存：修改已加密提交到本地分支，入口文件已更新。"),
    "unchanged": ("ok", "内容没有变化。"),
    "invalid": ("warn", "修改已写入工作副本，但还没有生效。修正下方的问题后再保存一次。"),
}


@dataclass(frozen=True)
class PageInput:
    repo_top: Path
    workflow_dir: Path
    flow: Flow
    problems: list[str]
    history: History | None
    revision: str
    guard: GuardState
    query: Mapping[str, str]

    @property
    def stages(self) -> list[Stage]:
        return self.flow.stages

    @property
    def routes(self) -> list[Route]:
        return self.flow.routes

    @property
    def selected(self) -> str | None:
        return self.query.get("stage")

    @property
    def message(self) -> str | None:
        return self.query.get("msg")

    @property
    def error(self) -> str | None:
        return self.query.get("error")


def _failure_options(stages: list[Stage], stage: Stage) -> str:
    position = stages.index(stage)
    choices = [("", "不回退，在本环节内处理")]
    choices += [(s.id, s.title) for s in stages[:position] if s.enabled]
    if stage.on_failure and stage.on_failure not in {value for value, _ in choices}:
        choices.append((stage.on_failure, f"{stage.on_failure}（无效：不在前面或已停用）"))
    current = stage.on_failure or ""
    return "".join(
        f'<option value="{escape(value)}"{" selected" if value == current else ""}>{escape(text)}</option>'
        for value, text in choices
    )


def _stage_link(stage: Stage) -> str:
    return f"?stage={quote(stage.id)}#edit"


def _revision_field(page: PageInput) -> str:
    return f'<input type="hidden" name="revision" value="{escape(page.revision)}">'


def _post_fields(page: PageInput, stage_id: str) -> str:
    return f'<input type="hidden" name="stage" value="{escape(stage_id)}">{_revision_field(page)}'


def _stage_checks(page: PageInput, chosen: list[str]) -> str:
    boxes = []
    for stage in page.stages:
        note = "" if stage.enabled else "（已停用）"
        checked = " checked" if stage.id in chosen else ""
        boxes.append(
            f'<label class="check"><input type="checkbox" name="stages" value="{escape(stage.id)}"{checked}>'
            f" {escape(stage.title)}{note}</label>"
        )
    return f'<fieldset class="stage-checks"><legend>经过的环节</legend>{"".join(boxes)}</fieldset>'


def routes_html(page: PageInput) -> str:
    parts = [
        '<section class="panel" id="routes" aria-labelledby="routes-title">',
        '<h2 id="routes-title">任务类型</h2>',
        '<p class="hint">不同的任务可以只经过一部分环节，例如评审已有 PR 时跳过需求澄清和方案设计。'
        "新会话先判断任务属于哪一类，再只经过这类任务勾选的环节，顺序与环节设置一致。"
        "不设任务类型时，所有任务经过全部启用的环节。</p>",
    ]
    for route in page.routes:
        parts.append(
            f'<form method="post" action="route" class="stage-form" id="route-{escape(route.id)}">'
            f'<input type="hidden" name="route" value="{escape(route.id)}">{_revision_field(page)}'
            '<div class="fields">'
            f'<label class="field">名称<input type="text" name="title" value="{escape(route.title)}" required maxlength="40"></label>'
            f'<label class="field wide">适用的请求<input type="text" name="summary" value="{escape(route.summary)}" maxlength="160"></label>'
            f"</div>{_stage_checks(page, route.stages)}"
            '<div class="actions"><button type="submit" name="op" value="update">应用</button>'
            '<details class="confirm-delete"><summary>删除任务类型</summary>'
            '<button type="submit" name="op" value="delete" class="danger">确认删除</button></details></div></form>'
        )
    parts.append(
        '<form method="post" action="route" class="block">'
        f'<input type="hidden" name="op" value="create">{_revision_field(page)}'
        '<div class="fields">'
        '<label class="field">新增任务类型：名称<input type="text" name="title" required maxlength="40" placeholder="例如 只改文档"></label>'
        '<label class="field wide">适用的请求<input type="text" name="summary" maxlength="160" placeholder="例如 修改 README 或 docs 下的文档"></label>'
        f"</div>{_stage_checks(page, [])}"
        '<div class="actions"><button type="submit" class="secondary">新增</button></div></form>'
    )
    parts.append("</section>")
    return "".join(parts)


def settings_html(page: PageInput) -> str:
    parts = [
        '<section class="panel" aria-labelledby="settings-title">',
        '<h2 id="settings-title">环节设置</h2>',
        '<p class="hint">取消“启用”即可去掉用不着的环节，说明和插件会保留，之后可以重新启用。'
        "点击环节名称编辑它的说明和插件。</p>",
    ]
    for number, stage in enumerate(page.stages, 1):
        count = len(plugins(page.workflow_dir, stage.id))
        off = "" if stage.enabled else " off"
        parts.append(
            f'<form method="post" action="stage" class="stage-form{off}" id="stage-{escape(stage.id)}">'
            f"{_post_fields(page, stage.id)}"
            f'<div class="stage-head"><span class="step">{number}</span>'
            f'<a class="stage-link" href="{escape(_stage_link(stage))}">{escape(stage.title)}</a>'
            f'<span class="muted">说明与插件（{count}）</span></div>'
            '<div class="fields">'
            f'<label class="field">名称<input type="text" name="title" value="{escape(stage.title)}" required maxlength="40"></label>'
            f'<label class="field">未通过时回到<select name="on_failure">{_failure_options(page.stages, stage)}</select></label>'
            f'<label class="field wide">简介<input type="text" name="summary" value="{escape(stage.summary)}" maxlength="160"></label>'
            f'<label class="check"><input type="checkbox" name="enabled"{" checked" if stage.enabled else ""}> 启用这个环节</label>'
            f'<label class="check"><input type="checkbox" name="confirm"{" checked" if stage.confirm else ""}> 完成后等待用户确认</label>'
            '</div><div class="actions"><button type="submit">应用</button></div></form>'
        )
    parts.append("</section>")
    return '<div class="side">' + "".join(parts) + routes_html(page) + "</div>"


def editor_html(page: PageInput, stage: Stage) -> str:
    doc = stage_doc(page.workflow_dir, stage.id)
    body = doc.read_text(encoding="utf-8") if doc.is_file() else ""
    fields = _post_fields(page, stage.id)
    parts = [
        '<section class="panel" id="edit" aria-labelledby="edit-title">',
        '<p><a href="./">← 返回环节设置</a></p>',
        f'<h2 id="edit-title">「{escape(stage.title)}」的说明与插件</h2>',
        '<form method="post" action="doc" class="block">'
        f'{fields}'
        '<label class="field">环节说明（Markdown）：进入本环节时 agent 先读这份说明'
        f'<textarea name="body" rows="16">{escape(body)}</textarea></label>'
        '<div class="actions"><button type="submit">保存说明</button></div></form>',
        "<h3>插件</h3>",
        '<p class="hint">插件是补充本环节做法的 Markdown 文件，例如远程编译机的连接方式、本环节要调用的技能。'
        "进入本环节时，agent 会读完这里的每个插件；插件与环节说明冲突时，以插件为准。"
        "模板中的 {{…}} 是待填写的内容，全部填完之前，对流程的任何修改都不会生效。</p>",
    ]
    for plugin in plugins(page.workflow_dir, stage.id):
        text = plugin.path.read_text(encoding="utf-8")
        parts.append(
            '<form method="post" action="plugin" class="plugin">'
            f'{fields}'
            f'<input type="hidden" name="name" value="{escape(plugin.name)}">'
            f"<h4>{escape(plugin.title)} <code>{escape(plugin.name)}</code></h4>"
            f'<textarea name="body" rows="12" aria-label="{escape(plugin.title)}">{escape(text)}</textarea>'
            '<div class="actions"><button type="submit" name="op" value="update">保存插件</button>'
            '<details class="confirm-delete"><summary>删除插件</summary>'
            '<button type="submit" name="op" value="delete" class="danger">确认删除</button></details></div></form>'
        )
    templates = plugin_templates(stage.id)
    if templates:
        groups = [
            ("适合本环节", [t for t in templates if t.recommended]),
            ("其他环节的模板", [t for t in templates if not t.recommended]),
        ]
        options = "".join(
            f'<optgroup label="{label}">'
            + "".join(f'<option value="{escape(t.key)}">{escape(t.title)}（{escape(t.key)}）</option>' for t in items)
            + "</optgroup>"
            for label, items in groups
            if items
        )
        parts.append(
            '<form method="post" action="plugin" class="block">'
            f'{fields}<input type="hidden" name="op" value="template">'
            f'<label class="field">从模板添加插件<select name="template">{options}</select></label>'
            '<div class="actions"><button type="submit" class="secondary">添加</button></div></form>'
        )
    parts.append(
        '<form method="post" action="plugin" class="block">'
        f'{fields}<input type="hidden" name="op" value="create">'
        '<label class="field">新建空白插件：文件名（字母、数字、汉字、连字符或下划线）'
        '<input type="text" name="name" required maxlength="48" placeholder="例如 remote-build"></label>'
        '<label class="field">内容（第一行“# 标题”作为插件名称）'
        '<textarea name="body" rows="6"># 插件标题\n\n</textarea></label>'
        '<div class="actions"><button type="submit" class="secondary">新建插件</button></div></form>'
    )
    parts.append("</section>")
    return "".join(parts)


def notices_html(page: PageInput) -> str:
    parts = []
    if page.message in MESSAGES and not (page.message == "invalid" and not page.problems):
        tone, text = MESSAGES[page.message]
        parts.append(f'<p class="flash {tone}" role="status">{escape(text)}</p>')
    if page.error:
        parts.append(f'<p class="flash warn" role="alert">{escape(page.error)}</p>')
    if not page.guard.installed:
        parts.append(f'<p class="flash warn" role="alert">推送保护未安装：{escape(page.guard.reason or "")}</p>')
    if page.problems:
        items = "".join(f"<li>{escape(problem)}</li>" for problem in page.problems)
        parts.append(
            '<div class="problems" role="alert"><strong>以下问题修正之前，修改不会生效：</strong>'
            f"<ul>{items}</ul></div>"
        )
    return f'<div class="notices">{"".join(parts)}</div>' if parts else ""


def render_page(page: PageInput) -> str:
    carried = {"stage": page.selected} if page.selected else {}
    preview = render_preview(page.flow, page.workflow_dir, page.query, _stage_link, carried)
    css = (ASSETS / "page.css").read_text(encoding="utf-8")
    selected = next((s for s in page.stages if s.id == page.selected), None)
    guard_note = "推送保护已安装，推送该分支会被拒绝。" if page.guard.installed else ""
    side = editor_html(page, selected) if selected else settings_html(page)
    if page.history is None:
        saved = "尚未保存"
    else:
        saved = f"共 {page.history.count} 个版本，最近保存于 {escape(page.history.last_saved)}"
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>开发流程 · devflow</title><style>{css}\n{preview.css}</style></head><body>"
        '<header class="top"><h1>开发流程</h1>'
        f'<p class="meta">仓库 <code>{escape(str(page.repo_top))}</code> · 本地分支 <code>{BRANCH_NAME}</code> · {saved}</p>'
        '<p class="meta">点击“应用”或“保存”后，通过校验的修改会加密提交到本地分支，并更新 agent 读取的入口文件。'
        f"{guard_note}</p></header>"
        f"{notices_html(page)}"
        '<main class="layout">'
        '<section class="panel preview" aria-labelledby="preview-title">'
        '<h2 id="preview-title">流程预览</h2>'
        f"{preview.html}</section>"
        f"{side}</main></body></html>"
    )
