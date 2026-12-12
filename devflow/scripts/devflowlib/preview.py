from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from html import escape
from pathlib import Path

from .workflow import Flow, Route, Stage, enabled, failure_return, failure_target, plugins

STEP_SECONDS = 1.3
# Share of each slot spent fading, so a stage lights up smoothly instead of blinking.
FADE = 0.12
NO_DEMO_FAILURE = "none"
# The failure users most want to see is a red pipeline, so the template's CI stage plays first.
DEFAULT_DEMO_STAGE = "ci"
NODE_STYLES = {
    "idle": "background-color: var(--card); border-color: var(--line); box-shadow: 0 0 0 0 transparent;",
    "active": "background-color: var(--accent-soft); border-color: var(--accent); box-shadow: 0 0 0 4px var(--accent-ring);",
    "failed": "background-color: var(--bad-soft); border-color: var(--bad); box-shadow: 0 0 0 4px var(--bad-ring);",
    "done": "background-color: var(--good-soft); border-color: var(--good); box-shadow: 0 0 0 0 transparent;",
}
EDGE_STYLES = {
    "idle": "color: var(--edge); opacity: 0.5;",
    "hot": "color: var(--bad); opacity: 1;",
}
CAPTION_STYLES = {
    "hidden": "opacity: 0; transform: translateY(0.25rem);",
    "shown": "opacity: 1; transform: none;",
}


@dataclass(frozen=True)
class Edge:
    source: int
    target: int
    lane: int


@dataclass(frozen=True)
class Slot:
    caption: str
    label: str | None
    nodes: dict[int, str]
    edge_hot: bool


@dataclass(frozen=True)
class Preview:
    html: str
    css: str


def render_preview(
    flow: Flow,
    workflow_dir: Path,
    query: Mapping[str, str],
    stage_link: Callable[[Stage], str],
    carried: Mapping[str, str],
) -> Preview:
    active = enabled(flow.stages)
    route, sequence = demo_sequence(flow, active, query.get("route"))
    edges = build_edges(active)
    demo = pick_demo_edge(edges, active, sequence, query.get("fail"))
    slots = timeline(active, sequence, demo) if sequence else []
    picker = demo_picker(flow, route, active, sequence, edges, demo, carried)
    css = flow_css(active, edges, demo, slots) if sequence else ""
    return Preview(html=picker + flow_html(workflow_dir, active, sequence, edges, demo, slots, stage_link), css=css)


def demo_sequence(flow: Flow, active: list[Stage], route_id: str | None) -> tuple[Route | None, list[Stage]]:
    if not flow.routes:
        return None, active
    route = next((r for r in flow.routes if r.id == route_id), flow.routes[0])
    wanted = set(route.stages)
    return route, [stage for stage in active if stage.id in wanted]


def build_edges(active: list[Stage]) -> list[Edge]:
    pairs = []
    for index, stage in enumerate(active):
        target = failure_target(active, stage)
        if target is not None:
            pairs.append((index, active.index(target)))
    edges: list[Edge] = []
    for source, target in sorted(pairs, key=lambda pair: pair[0] - pair[1]):
        lane = 1
        while any(
            edge.lane == lane and edge.target <= source and target <= edge.source for edge in edges
        ):
            lane += 1
        edges.append(Edge(source=source, target=target, lane=lane))
    return edges


def _demo_choices(edges: list[Edge], active: list[Stage], sequence: list[Stage]) -> list[Edge]:
    return [edge for edge in edges if active[edge.source] in sequence]


def pick_demo_edge(edges: list[Edge], active: list[Stage], sequence: list[Stage], choice: str | None) -> Edge | None:
    choices = _demo_choices(edges, active, sequence)
    if choice == NO_DEMO_FAILURE or not choices:
        return None
    # A choice left over from another task type falls back to the default demonstration.
    for wanted in (choice, DEFAULT_DEMO_STAGE):
        chosen = next((edge for edge in choices if active[edge.source].id == wanted), None)
        if chosen is not None:
            return chosen
    return max(choices, key=lambda edge: edge.source)


def timeline(active: list[Stage], sequence: list[Stage], demo: Edge | None) -> list[Slot]:
    slots: list[Slot] = []
    passed: set[int] = set()

    def enter(stage: Stage, caption: str, hot: bool = False) -> None:
        index = active.index(stage)
        slots.append(Slot(caption, stage.title, {index: "active"}, hot))
        passed.add(index)

    failing = active[demo.source] if demo else None
    stop = sequence.index(failing) + 1 if failing else len(sequence)
    for stage in sequence[:stop]:
        enter(stage, f"进入「{stage.title}」")
    if failing is not None:
        failure = failure_return(active, sequence, failing)
        target = failure.target
        slots.append(Slot(f"「{failing.title}」未通过，回到「{target.title}」", None, {demo.source: "failed"}, True))
        enter(target, f"在「{target.title}」修正问题", hot=True)
        for stage in [*failure.through, failing]:
            enter(stage, f"{'重新进入' if active.index(stage) in passed else '进入'}「{stage.title}」")
        for stage in sequence[stop:]:
            enter(stage, f"进入「{stage.title}」")
    slots.append(Slot("流程完成", "完成", {index: "done" for index in sorted(passed)}, False))
    return slots


def keyframes(name: str, states: list[str], styles: dict[str, str]) -> str:
    total = len(states)
    width = 100 / total
    stops: dict[str, list[str]] = {}
    for slot, state in enumerate(states):
        start = 0.0 if slot == 0 else slot * width + width * FADE
        end = 100.0 if slot == total - 1 else (slot + 1) * width - width * FADE
        stops.setdefault(state, []).extend([f"{start:.3f}%", f"{end:.3f}%"])
    body = " ".join(f"{', '.join(points)} {{ {styles[state]} }}" for state, points in stops.items())
    return f"@keyframes {name} {{ {body} }}"


def flow_css(active: list[Stage], edges: list[Edge], demo: Edge | None, slots: list[Slot]) -> str:
    lanes = max((edge.lane for edge in edges), default=0)
    columns = "minmax(0, 1fr)" + (f" repeat({lanes}, var(--lane))" if lanes else "")
    rules = [
        f".preview {{ --cycle: {len(slots) * STEP_SECONDS:.1f}s; }}",
        f".flow {{ grid-template-columns: {columns}; }}",
    ]
    for index in range(len(active)):
        states = [slot.nodes.get(index, "idle") for slot in slots]
        rules.append(f".flow .n{index} {{ grid-row: {index + 1}; animation-name: node{index}; }}")
        rules.append(keyframes(f"node{index}", states, NODE_STYLES))
    for number, edge in enumerate(edges):
        rules.append(
            f".flow .e{number} {{ grid-row: {edge.target + 1} / {edge.source + 2}; "
            f"grid-column: 2 / span {edge.lane}; }}"
        )
    if demo is not None:
        rules.append(".flow .edge.demo { animation-name: demo-edge; }")
        rules.append(keyframes("demo-edge", ["hot" if s.edge_hot else "idle" for s in slots], EDGE_STYLES))
    for number in range(len(slots)):
        states = ["shown" if other == number else "hidden" for other in range(len(slots))]
        rules.append(f".captions .c{number} {{ animation-name: caption{number}; }}")
        rules.append(keyframes(f"caption{number}", states, CAPTION_STYLES))
    return "\n".join(rules)


def _tags(active: list[Stage], stage: Stage, workflow_dir: Path) -> str:
    tags = []
    if stage.confirm:
        tags.append('<span class="tag gate">完成后等待确认</span>')
    count = len(plugins(workflow_dir, stage.id))
    if count:
        tags.append(f'<span class="tag">插件 {count} 个</span>')
    target = failure_target(active, stage)
    if target is not None:
        tags.append(f'<span class="tag back">未通过 ↩ {escape(target.title)}</span>')
    return f'<p class="tags">{"".join(tags)}</p>' if tags else ""


def flow_html(
    workflow_dir: Path,
    active: list[Stage],
    sequence: list[Stage],
    edges: list[Edge],
    demo: Edge | None,
    slots: list[Slot],
    stage_link: Callable[[Stage], str],
) -> str:
    if not sequence:
        return '<p class="hint">这类任务没有启用的环节。</p>'
    parts = ['<div class="flow">']
    for index, stage in enumerate(active):
        summary = f'<p class="summary">{escape(stage.summary)}</p>' if stage.summary else ""
        skipped = "" if stage in sequence else " skip"
        parts.append(
            f'<article class="node n{index}{skipped}"><span class="step">{index + 1}</span>'
            f'<div class="node-body"><h3><a href="{escape(stage_link(stage))}">{escape(stage.title)}</a></h3>'
            f"{summary}{_tags(active, stage, workflow_dir)}</div></article>"
        )
    for number, edge in enumerate(edges):
        label = f"「{active[edge.source].title}」未通过时回到「{active[edge.target].title}」"
        demo_class = " demo" if edge == demo else ""
        parts.append(f'<div class="edge e{number}{demo_class}" title="{escape(label)}" aria-hidden="true"></div>')
    parts.append("</div>")
    captions = "".join(
        f'<span class="c{number}">{escape(slot.caption)}</span>' for number, slot in enumerate(slots)
    )
    path_items: list[str] = []
    for slot in slots:
        if slot.label is None:
            path_items[-1] += "（未通过）"
        else:
            path_items.append(slot.label)
    parts.append(f'<p class="captions" aria-hidden="true">{captions}</p>')
    parts.append(f'<p class="path">演示路径：{escape(" → ".join(path_items))}</p>')
    return "".join(parts)


def _options(options: list[tuple[str, str, bool]]) -> str:
    return "".join(
        f'<option value="{escape(value)}"{" selected" if chosen else ""}>{escape(text)}</option>'
        for value, text, chosen in options
    )


def demo_picker(
    flow: Flow,
    route: Route | None,
    active: list[Stage],
    sequence: list[Stage],
    edges: list[Edge],
    demo: Edge | None,
    carried: Mapping[str, str],
) -> str:
    failures = [(NO_DEMO_FAILURE, "不演示失败", demo is None)]
    for edge in _demo_choices(edges, active, sequence):
        stage = active[edge.source]
        failures.append((stage.id, f"「{stage.title}」未通过", edge == demo))
    route_field = ""
    if route is not None:
        routes = [(r.id, r.title, r.id == route.id) for r in flow.routes]
        route_field = f'<label class="field">任务类型<select name="route">{_options(routes)}</select></label>'
    keep = "".join(
        f'<input type="hidden" name="{escape(name)}" value="{escape(value)}">' for name, value in carried.items()
    )
    return (
        '<form method="get" class="demo-picker">'
        f"{route_field}"
        f'<label class="field">演示哪个环节未通过<select name="fail">{_options(failures)}</select></label>'
        f'{keep}<button type="submit" class="secondary">播放</button></form>'
    )
