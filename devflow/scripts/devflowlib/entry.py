from __future__ import annotations

import shlex
from collections import Counter
from pathlib import Path
from typing import Any

from .workflow import failure_return, failure_target, plugins, stage_doc

RULE_WITHOUT_TYPES = "修改代码、配置或文档的任务，按下表的顺序经过各个环节；只回答问题、不修改文件的任务不使用本流程。"
RULE_WITH_TYPES = (
    "请求会修改代码、配置或文档时，先按下方「任务类型」表判断属于哪一类，然后按下方环节表的顺序，只经过这类任务列出的环节。"
    "同时符合多类时，选经过环节最多的一类；都不符合时，按「任务类型」表的第一类处理，并在第一次汇报时说明。"
    "请求不修改文件时，只有「任务类型」表中某一类明确适用，才使用本流程。"
)


def _distinct_titles(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counts = Counter(item["title"] for item in items)
    result = []
    for item in items:
        title = item["title"]
        if counts[title] > 1:
            while (title := f"{title}（{item['id']}）") in counts:
                pass
        result.append({**item, "title": title} if title != item["title"] else item)
    return result


def _group(pairs: list[tuple[dict[str, Any] | None, object]]) -> list[tuple[object, str]]:
    groups: dict[object, list[dict[str, Any] | None]] = {}
    for route, key in pairs:
        groups.setdefault(key, []).append(route)
    return [(k, "".join(f"「{r['title']}」" for r in rs if r is not None)) for k, rs in groups.items()]


def _after(paths: list[tuple[dict[str, Any] | None, list[dict[str, Any]]]], stage: dict[str, Any]) -> str:
    groups = _group([(r, seq[i + 1]["title"] if (i := seq.index(stage)) + 1 < len(seq) else None) for r, seq in paths if stage in seq])
    if len(groups) == 1:
        nxt = groups[0][0]
        if nxt is None:
            return "向用户汇报结果，等用户确认后流程结束。" if stage["confirm"] else "向用户汇报结果，流程结束。"
        return f"向用户汇报本环节的产出，等用户确认后再进入「{nxt}」。" if stage["confirm"] else f"进入「{nxt}」。"
    end = "流程结束" if stage["confirm"] else "向用户汇报结果，流程结束"
    prefix = "向用户汇报本环节的产出，等用户确认后，按任务类型继续：" if stage["confirm"] else "按任务类型继续："
    return prefix + "；".join(f"{names}{f'进入「{nxt}」' if nxt else end}" for nxt, names in groups) + "。"


def _on_failure(paths: list[tuple[dict[str, Any] | None, list[dict[str, Any]]]], active: list[dict[str, Any]], stage: dict[str, Any], target: dict[str, Any]) -> str:
    groups = _group([(r, tuple(s["title"] for s in failure_return(active, seq, stage)[1])) for r, seq in paths if stage in seq])
    if len(groups) == 1:
        mid = f"依次重新经过{''.join(f'「{t}」' for t in groups[0][0])}，" if groups[0][0] else ""
        return f"回到「{target['title']}」，修正后{mid}再回到本环节。"
    parts = [f"{names}依次重新经过{''.join(f'「{t}」' for t in ts)}，再回到本环节" if ts else f"{names}直接回到本环节" for ts, names in groups]
    return f"回到「{target['title']}」，修正后按任务类型继续：" + "；".join(parts) + "。"


def render_entry(
    directory: Path, editable: Path, entry_file: Path, flow: tuple[list[dict[str, Any]], list[dict[str, Any]]], cli: Path, format_reference: Path
) -> str:
    cell = lambda text: " ".join(text.splitlines()).replace("|", "\\|")
    active = _distinct_titles([s for s in flow[0] if s["enabled"]])
    types = [(r, [s for s in active if s["id"] in set(r["stages"])]) for r in _distinct_titles(flow[1])]
    paths = list(types) or [(None, active)]
    script = shlex.quote(str(cli))
    lines = [
        "# 本项目的开发流程", "",
        f"本文件由 devflow 根据流程目录 `{editable}` 生成，只存在于本机。不要直接修改本文件，也不要把本文件或流程目录中的内容写进仓库中被跟踪的文件。"
        f"修改流程时，使用 `python3 {script} edit -- <命令>` 在工作副本中持锁读取和修改文件，命令成功后自动保存。"
        f"不要在锁外读改写流程。仅在确认没有其他写入者时才手工修改并运行 `python3 {script} save`。需要在网页上预览和调整流程时，在后台运行 `python3 {script} serve`。"
        f"流程目录中各文件的格式和校验规则见 `{format_reference}`。", "",
        (RULE_WITH_TYPES if types else RULE_WITHOUT_TYPES) + "进入一个环节时，先完整阅读该环节的说明文件和全部插件文件，再开始该环节的工作。插件补充或修改环节说明中的做法，两者冲突时以插件为准。若路径已失效，重新读取本入口并按最新版本定位文件。", "",
        "遵循项目规则和适用的技能说明。在已有授权范围内执行流程，不重复请求许可。到达确认点时等待用户确认。流程本身不授予额外权限。", "",
        "需要委派时，先检查当前环境中有哪些工具或服务能创建子任务、查询状态、获取结果和取消任务。优先选择用户能查看和管理任务、子会话能读取本机入口文件的服务。由 agent 将这些操作映射到可用接口。没有满足要求的服务时，在当前会话完成工作。"
        f"在委派内容中写明本文件的路径 `{entry_file}`，要求对方先完整阅读本文件，再按其中的环节工作；不要把流程的内容复制进委派内容。保存任务标识，跟踪到结束并核实结果。", "",
        "某个环节未通过而回到前面的环节时，把未通过的原因带回去：在回到的环节中先复现或确认这个原因，再按该环节的做法继续；无法复现时，停下来告知用户。回退期间按失败环节指定的路径执行，保留各环节的确认点，暂不采用沿途环节的常规下一步。重新通过失败环节后，再按原任务类型继续。", "",
        "| 顺序 | 环节 | 完成后等待用户确认 | 未通过时回到 |", "| --- | --- | --- | --- |",
        *(f"| {n} | {cell(s['title'])} | {'是' if s['confirm'] else '否'} | {cell(t['title']) if (t := failure_target(active, s)) else '—'} |" for n, s in enumerate(active, 1)),
    ]
    if types:
        lines += ["", "## 任务类型", "", "| 任务类型 | 适用的请求 | 经过的环节 |", "| --- | --- | --- |"]
        lines += [f"| {cell(r['title'])} | {cell(r['summary'])} | {cell(' → '.join(s['title'] for s in seq))} |" for r, seq in types]
    for index, s in enumerate(active, 1):
        lines += ["", f"## {index}. {s['title']}", "", *([s["summary"], ""] if s["summary"] else []), f"- 说明文件：`{stage_doc(directory, s['id'])}`"]
        lines += ["- 插件文件：", *(f"  - `{path}`：{title}" for _, path, title in found)] if (found := plugins(directory, s["id"])) else ["- 插件文件：无"]
        lines.append(f"- 完成后：{_after(paths, s)}")
        if t := failure_target(active, s):
            lines.append(f"- 未通过时：{_on_failure(paths, active, s, t)}")
    return "\n".join(lines) + "\n"
