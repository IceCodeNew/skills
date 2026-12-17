from __future__ import annotations

import shlex
from collections import Counter
from pathlib import Path
from typing import Any

from .storage import CLI, FORMAT_REFERENCE, Repo
from .workflow import failure_return, failure_target, plugins, stage_doc

RULE_WITHOUT_TYPES = "修改代码、配置或文档的任务按表顺序经过各环节；不改文件的问答不使用本流程。"
RULE_WITH_TYPES = (
    "修改代码、配置或文档时先按「任务类型」表归类（多类匹配取环节最多者，均不匹配按首类并在首次汇报说明），按环节表顺序仅经该类列出的环节；"
    "不改文件的请求仅当某任务类型明确适用时使用本流程。"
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
        return f"向用户汇报产出，等用户确认后再进入「{nxt}」。" if stage["confirm"] else f"进入「{nxt}」。"
    end = "流程结束" if stage["confirm"] else "向用户汇报结果，流程结束"
    prefix = "向用户汇报产出，等用户确认后按任务类型继续：" if stage["confirm"] else "按任务类型继续："
    return prefix + "；".join(f"{names}{f'进入「{nxt}」' if nxt else end}" for nxt, names in groups) + "。"


def _on_failure(paths: list[tuple[dict[str, Any] | None, list[dict[str, Any]]]], active: list[dict[str, Any]], stage: dict[str, Any], target: dict[str, Any]) -> str:
    groups = _group([(r, tuple(s["title"] for s in failure_return(active, seq, stage)[1])) for r, seq in paths if stage in seq])
    if len(groups) == 1:
        mid = f"依次重新经过{''.join(f'「{t}」' for t in groups[0][0])}，" if groups[0][0] else ""
        return f"回到「{target['title']}」，修正后{mid}再回到本环节。"
    parts = [f"{names}依次重新经过{''.join(f'「{t}」' for t in ts)}，再回到本环节" if ts else f"{names}直接回到本环节" for ts, names in groups]
    return f"回到「{target['title']}」，修正后按任务类型继续：" + "；".join(parts) + "。"


def render_entry(repo: Repo, published: Path, flow: tuple[list[dict[str, Any]], list[dict[str, Any]]]) -> str:
    cell = lambda text: " ".join(text.splitlines()).replace("|", "\\|")
    active = _distinct_titles([s for s in flow[0] if s["enabled"]])
    types = [(r, [s for s in active if s["id"] in set(r["stages"])]) for r in _distinct_titles(flow[1])]
    paths = list(types) or [(None, active)]
    script = shlex.quote(str(CLI))
    lines = [
        "# 本项目的开发流程", "",
        f"本文件由 devflow 根据 `{repo.workflow_dir}` 生成，仅存本机，勿直接修改或写入仓库跟踪文件。"
        f"改流程用 `python3 {script} edit -- <命令>` 持锁读写并自动保存（仅确认无其他写入者时才手工改后跑 `python3 {script} save`）；"
        f"网页编辑在后台跑 `python3 {script} serve`。格式和校验规则见 `{FORMAT_REFERENCE}`。", "",
        (RULE_WITH_TYPES if types else RULE_WITHOUT_TYPES) + "进入环节前须完整阅读其说明和全部插件（冲突以插件为准）；路径失效时重读本入口定位。", "",
        "遵循项目规则与适用技能，在已有授权内执行，不重复索权；遇确认点等用户确认，流程本身不授予额外权限。", "",
        "需委派时优先选用用户可查看管理、子会话可读本机入口且支持创建子任务、查询状态、获取结果、取消任务的服务，否则在当前会话完成。"
        f"在委派内容中写明本文件的路径 `{repo.entry_file}`，要求先完整阅读再按环节执行，勿复制流程正文；记录任务标识并核实结果。", "",
        "回退到前置环节时带回失败原因先复现确认（无法复现则停下告知用户）。回退期间按失败环节指定的路径执行，保留各环节确认点，暂不走沿途常规下一步，重新通过后再恢复原任务类型。", "",
        "| 顺序 | 环节 | 完成后等待用户确认 | 未通过时回到 |", "| --- | --- | --- | --- |",
        *(f"| {n} | {cell(s['title'])} | {'是' if s['confirm'] else '否'} | {cell(t['title']) if (t := failure_target(active, s)) else '—'} |" for n, s in enumerate(active, 1)),
    ]
    if types:
        lines += ["", "## 任务类型", "", "| 任务类型 | 适用的请求 | 经过的环节 |", "| --- | --- | --- |"]
        lines += [f"| {cell(r['title'])} | {cell(r['summary'])} | {cell(' → '.join(s['title'] for s in seq))} |" for r, seq in types]
    for index, s in enumerate(active, 1):
        lines += ["", f"## {index}. {s['title']}", "", *([s["summary"], ""] if s["summary"] else []), f"- 说明文件：`{stage_doc(published, s['id'])}`"]
        lines += ["- 插件文件：", *(f"  - `{path}`：{title}" for _, path, title in found)] if (found := plugins(published, s["id"])) else ["- 插件文件：无"]
        lines.append(f"- 完成后：{_after(paths, s)}")
        if t := failure_target(active, s):
            lines.append(f"- 未通过时：{_on_failure(paths, active, s, t)}")
    return "\n".join(lines) + "\n"
