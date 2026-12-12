from __future__ import annotations

import shlex
from pathlib import Path

from .workflow import Flow, Route, Stage, enabled, failure_target, plugins, stage_doc, task_types

SCRIPT = Path(__file__).resolve().parents[1] / "devflow.py"
FORMAT = Path(__file__).resolve().parents[2] / "references" / "format.md"
RULE_WITHOUT_TYPES = (
    "修改代码、配置或文档的任务，按下表的顺序经过各个环节；只回答问题、不修改文件的任务不使用本流程。"
)
RULE_WITH_TYPES = (
    "请求会修改代码、配置或文档时，先按下方「任务类型」表判断属于哪一类，然后按下方环节表的顺序，只经过这类任务列出的环节。"
    "同时符合多类时，选经过环节最多的一类；都不符合时，按「任务类型」表的第一类处理，并在第一次汇报时说明。"
    "请求不修改文件时，只有「任务类型」表中某一类明确适用，才使用本流程。"
)
TaskPath = tuple[Route | None, list[Stage]]


def render_entry(directory: Path, entry_file: Path, flow: Flow) -> str:
    active = enabled(flow.stages)
    types = task_types(flow)
    paths: list[TaskPath] = list(types) or [(None, active)]
    script = shlex.quote(str(SCRIPT))
    lines = [
        "# 本项目的开发流程",
        "",
        f"本文件由 devflow 根据流程目录 `{directory}` 生成，只存在于本机。"
        "不要直接修改本文件，也不要把本文件或流程目录中的内容写进仓库中被跟踪的文件。"
        f"修改流程时，编辑流程目录中的文件后运行 `python3 {script} save`；"
        f"需要在网页上预览和调整流程时，在后台运行 `python3 {script} serve`。"
        f"流程目录中各文件的格式和校验规则见 `{FORMAT}`。",
        "",
        (RULE_WITH_TYPES if types else RULE_WITHOUT_TYPES)
        + "进入一个环节时，先完整阅读该环节的说明文件和全部插件文件，再开始该环节的工作。"
        "插件补充或修改环节说明中的做法，两者冲突时以插件为准。",
        "",
        "本流程各环节写明要做的操作，用户已经同意，例如提交、推送任务分支、创建或更新 PR，执行时不再逐次征求同意。"
        "只在环节设置了完成后等待用户确认，或者要做的操作没有写在流程中时，才停下来询问，"
        "例如删除任务开始前就存在的分支、强制推送到共享分支。",
        "",
        f"把本仓库的任务委派给子会话或其他 agent 时，在委派内容中写明本文件的路径 `{entry_file}`，"
        "要求对方先完整阅读本文件，再按其中的环节工作；不要把流程的内容复制进委派内容。",
        "",
        "某个环节未通过而回到前面的环节时，把未通过的原因带回去：在回到的环节中先复现或确认这个原因，再按该环节的做法继续；"
        "无法复现时，停下来告知用户。",
        "",
        "| 顺序 | 环节 | 完成后等待用户确认 | 未通过时回到 |",
        "| --- | --- | --- | --- |",
    ]
    for number, stage in enumerate(active, 1):
        target = failure_target(active, stage)
        lines.append(
            f"| {number} | {_cell(stage.title)} | {'是' if stage.confirm else '否'} "
            f"| {_cell(target.title) if target else '—'} |"
        )
    if types:
        lines += ["", "## 任务类型", "", "| 任务类型 | 适用的请求 | 经过的环节 |", "| --- | --- | --- |"]
        for route, sequence in types:
            stages = " → ".join(stage.title for stage in sequence)
            lines.append(f"| {_cell(route.title)} | {_cell(route.summary)} | {_cell(stages)} |")
    for index, stage in enumerate(active):
        lines += ["", f"## {index + 1}. {stage.title}", ""]
        if stage.summary:
            lines += [stage.summary, ""]
        lines.append(f"- 说明文件：`{stage_doc(directory, stage.id)}`")
        found = plugins(directory, stage.id)
        if found:
            lines.append("- 插件文件：")
            lines += [f"  - `{plugin.path}`：{plugin.title}" for plugin in found]
        else:
            lines.append("- 插件文件：无")
        lines.append(f"- 完成后：{_after(paths, stage)}")
        target = failure_target(active, stage)
        if target is not None:
            lines.append(f"- 未通过时：{_on_failure(paths, active, stage, target)}")
    return "\n".join(lines) + "\n"


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def _group(pairs: list[tuple[Route | None, object]]) -> list[tuple[object, list[Route | None]]]:
    groups: dict[object, list[Route | None]] = {}
    for route, key in pairs:
        groups.setdefault(key, []).append(route)
    return list(groups.items())


def _names(routes: list[Route | None]) -> str:
    return "".join(f"「{route.title}」" for route in routes if route is not None)


def _after(paths: list[TaskPath], stage: Stage) -> str:
    following = []
    for route, sequence in paths:
        if stage in sequence:
            position = sequence.index(stage)
            following.append((route, sequence[position + 1] if position + 1 < len(sequence) else None))
    groups = _group([(route, nxt.title if nxt else None) for route, nxt in following])
    if len(groups) == 1:
        (next_title, _), = groups
        if next_title is None:
            return "向用户汇报结果，等用户确认后流程结束。" if stage.confirm else "向用户汇报结果，流程结束。"
        if stage.confirm:
            return f"向用户汇报本环节的产出，等用户确认后再进入「{next_title}」。"
        return f"进入「{next_title}」。"
    end = "流程结束" if stage.confirm else "向用户汇报结果，流程结束"
    parts = [
        f"{_names(routes)}{f'进入「{next_title}」' if next_title else end}" for next_title, routes in groups
    ]
    prefix = "向用户汇报本环节的产出，等用户确认后，按任务类型继续：" if stage.confirm else "按任务类型继续："
    return prefix + "；".join(parts) + "。"


def _on_failure(paths: list[TaskPath], active: list[Stage], stage: Stage, target: Stage) -> str:
    between = []
    for route, sequence in paths:
        if stage not in sequence:
            continue
        # A return to a stage this task type skips brings back every enabled stage between the two.
        path = sequence if target in sequence else active
        stages = path[path.index(target) + 1 : path.index(stage)]
        between.append((route, tuple(s.title for s in stages)))
    groups = _group(between)
    if len(groups) == 1:
        (titles, _), = groups
        if not titles:
            return f"回到「{target.title}」，修正后再回到本环节。"
        names = "".join(f"「{title}」" for title in titles)
        return f"回到「{target.title}」，修正后依次重新经过{names}，再回到本环节。"
    parts = []
    for titles, routes in groups:
        if titles:
            names = "".join(f"「{title}」" for title in titles)
            parts.append(f"{_names(routes)}依次重新经过{names}，再回到本环节")
        else:
            parts.append(f"{_names(routes)}直接回到本环节")
    return f"回到「{target.title}」，修正后按任务类型继续：" + "；".join(parts) + "。"
