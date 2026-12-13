from __future__ import annotations

from collections.abc import Callable, Mapping
from html import escape
from pathlib import Path
from typing import Any

from .workflow import failure_return, failure_target, plugins

STEP_SECONDS, FADE, NO_DEMO_FAILURE, DEFAULT_DEMO_STAGE = 1.3, 0.12, "_none", "ci"
NODE_STYLES = {
    "idle": "background-color: var(--card); border-color: var(--line); box-shadow: 0 0 0 0 transparent;",
    "active": "background-color: var(--accent-soft); border-color: var(--accent); box-shadow: 0 0 0 4px var(--accent-ring);",
    "failed": "background-color: var(--bad-soft); border-color: var(--bad); box-shadow: 0 0 0 4px var(--bad-ring);",
    "done": "background-color: var(--good-soft); border-color: var(--good); box-shadow: 0 0 0 0 transparent;",
}
EDGE_STYLES = {"idle": "color: var(--edge); opacity: 0.5;", "hot": "color: var(--bad); opacity: 1;"}
CAPTION_STYLES = {"hidden": "opacity: 0; transform: translateY(0.25rem);", "shown": "opacity: 1; transform: none;"}


def _keyframes(name: str, states: list[str], styles: dict[str, str]) -> str:
    w, stops = 100 / len(states), {}
    for i, state in enumerate(states):
        stops.setdefault(state, []).extend([f"{0.0 if i == 0 else i * w + w * FADE:.3f}%", f"{100.0 if i == len(states) - 1 else (i + 1) * w - w * FADE:.3f}%"])
    return f"@keyframes {name} {{ " + " ".join(f"{', '.join(pts)} {{ {styles[s]} }}" for s, pts in stops.items()) + " }"


def _timeline(active: list[dict[str, Any]], sequence: list[dict[str, Any]], demo: tuple[int, int, int] | None) -> list[tuple[str, str | None, dict[int, str], bool]]:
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
        target, through = failure_return(active, sequence, failing)
        slots.append((f"「{failing['title']}」未通过，回到「{target['title']}」", None, {demo[0]: "failed"}, True))
        enter(target, f"在「{target['title']}」修正问题", hot=True)
        for stage in [*through, failing]:
            enter(stage, f"{'重新进入' if active.index(stage) in passed else '进入'}「{stage['title']}」")
        for stage in sequence[stop:]:
            enter(stage, f"进入「{stage['title']}」")
    slots.append(("流程完成", "完成", {idx: "done" for idx in sorted(passed)}, False))
    return slots


def render_preview(
    flow: tuple[list[dict[str, Any]], list[dict[str, Any]]],
    workflow_dir: Path,
    query: Mapping[str, str],
    stage_link: Callable[[dict[str, Any]], str],
    carried: Mapping[str, str],
) -> tuple[str, str]:
    stages, routes = flow
    active = [s for s in stages if s["enabled"]]
    route = next((r for r in routes if r["id"] == query.get("route")), routes[0]) if routes else None
    sequence = [s for s in active if s["id"] in set(route["stages"])] if route else active
    edges: list[tuple[int, int, int]] = []
    for src, dst in sorted([(i, active.index(t)) for i, s in enumerate(active) if (t := failure_target(active, s)) is not None], key=lambda p: p[0] - p[1]):
        lane = next(l for l in range(1, len(edges) + 2) if not any(el == l and et <= src and dst <= es for es, et, el in edges))
        edges.append((src, dst, lane))
    choices = [e for e in edges if active[e[0]] in sequence]
    # A choice left over from another task type falls back to the default demonstration.
    if query.get("fail") == NO_DEMO_FAILURE or not choices:
        demo = None
    else:
        demo = next((e for w in (query.get("fail"), DEFAULT_DEMO_STAGE) for e in choices if active[e[0]]["id"] == w), max(choices, key=lambda e: e[0]))
    opts = lambda items: "".join(f'<option value="{escape(v)}"{" selected" if c else ""}>{escape(t)}</option>' for v, t, c in items)
    failures = [(NO_DEMO_FAILURE, "不演示失败", demo is None), *((active[e[0]]["id"], f"「{active[e[0]]['title']}」未通过", e == demo) for e in choices)]
    route_field = f'<label class="field">任务类型<select name="route">{opts([(r["id"], r["title"], r["id"] == route["id"]) for r in routes])}</select></label>' if route else ""
    keep = "".join(f'<input type="hidden" name="{escape(k)}" value="{escape(v)}">' for k, v in carried.items())
    picker = f'<form method="get" class="demo-picker">{route_field}<label class="field">演示哪个环节未通过<select name="fail">{opts(failures)}</select></label>{keep}<button type="submit" class="secondary">播放</button></form>'
    if not sequence:
        return picker + '<p class="hint">这类任务没有启用的环节。</p>', ""
    slots = _timeline(active, sequence, demo)
    parts = ['<div class="flow">']
    for i, s in enumerate(active):
        tags = (
            (['<span class="tag gate">完成后等待确认</span>'] if s["confirm"] else [])
            + ([f'<span class="tag">插件 {c} 个</span>'] if (c := len(plugins(workflow_dir, s["id"]))) else [])
            + ([f'<span class="tag back">未通过 ↩ {escape(t["title"])}</span>'] if (t := failure_target(active, s)) else [])
        )
        summary = f'<p class="summary">{escape(s["summary"])}</p>' if s["summary"] else ""
        tag_html = f'<p class="tags">{"".join(tags)}</p>' if tags else ""
        parts.append(f'<article class="node n{i}{"" if s in sequence else " skip"}"><span class="step">{i + 1}</span><div class="node-body"><h3><a href="{escape(stage_link(s))}">{escape(s["title"])}</a></h3>{summary}{tag_html}</div></article>')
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
