from __future__ import annotations

import shlex
from pathlib import Path

from .workflow import Stage, enabled, failure_target, plugins, stage_doc

SCRIPT = Path(__file__).resolve().parents[1] / "devflow.py"


def render_entry(directory: Path, stages: list[Stage]) -> str:
    active = enabled(stages)
    script = shlex.quote(str(SCRIPT))
    lines = [
        "# 本项目的开发流程",
        "",
        f"本文件由 devflow 根据流程目录 `{directory}` 生成，只存在于本机。"
        "不要直接修改本文件，也不要把本文件或流程目录中的内容写进仓库中被跟踪的文件。"
        f"修改流程时，编辑流程目录中的文件后运行 `python3 {script} save`；"
        f"需要在网页上预览和调整流程时，在后台运行 `python3 {script} serve`。",
        "",
        "修改代码、配置或文档的任务，按下表的顺序经过各个环节；只回答问题、不修改文件的任务不使用本流程。"
        "进入一个环节时，先完整阅读该环节的说明文件和全部插件文件，再开始该环节的工作。"
        "插件补充或修改环节说明中的做法，两者冲突时以插件为准。",
        "",
        "某个环节未通过而回到前面的环节时，把未通过的原因带回去：在回到的环节中先复现或确认这个原因，再按该环节的做法继续；"
        "无法复现时，停下来告知用户。",
        "",
        "| 顺序 | 环节 | 完成后等待用户确认 | 未通过时回到 |",
        "| --- | --- | --- | --- |",
    ]
    for number, stage in enumerate(active, 1):
        target = failure_target(stages, stage)
        lines.append(
            f"| {number} | {_cell(stage.title)} | {'是' if stage.confirm else '否'} "
            f"| {_cell(target.title) if target else '—'} |"
        )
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
        lines.append(f"- 完成后：{_after(active, index)}")
        target = failure_target(stages, stage)
        if target is not None:
            lines.append(f"- 未通过时：{_on_failure(active, index, target)}")
    return "\n".join(lines) + "\n"


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def _after(active: list[Stage], index: int) -> str:
    stage = active[index]
    if index + 1 == len(active):
        if stage.confirm:
            return "向用户汇报结果，等用户确认后流程结束。"
        return "向用户汇报结果，流程结束。"
    following = active[index + 1].title
    if stage.confirm:
        return f"向用户汇报本环节的产出，等用户确认后再进入「{following}」。"
    return f"进入「{following}」。"


def _on_failure(active: list[Stage], index: int, target: Stage) -> str:
    between = active[active.index(target) + 1 : index]
    if not between:
        return f"回到「{target.title}」，修正后再回到本环节。"
    names = "".join(f"「{stage.title}」" for stage in between)
    return f"回到「{target.title}」，修正后依次重新经过{names}，再回到本环节。"
