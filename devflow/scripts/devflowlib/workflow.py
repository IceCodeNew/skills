from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from .gitrepo import DevflowError

ASSETS = Path(__file__).resolve().parents[2] / "assets"
FLOW_FILE = "flow.json"
STAGE_FILE = "STAGE.md"
STAGE_ID = re.compile(r"[a-z][a-z0-9-]{0,31}")
PLACEHOLDER = re.compile(r"\{\{[^{}]*\}\}")
COMMON_TEMPLATES = "common"


@dataclass
class Stage:
    id: str
    title: str
    summary: str
    enabled: bool
    confirm: bool
    on_failure: str | None


@dataclass
class Route:
    id: str
    title: str
    summary: str
    stages: list[str]


@dataclass
class Flow:
    stages: list[Stage]
    routes: list[Route]


@dataclass(frozen=True)
class Plugin:
    name: str
    path: Path
    title: str


@dataclass(frozen=True)
class PluginTemplate:
    key: str
    title: str
    path: Path
    recommended: bool


def install_template(destination: Path) -> None:
    source = ASSETS / "template"
    destination.mkdir(parents=True)
    # Copy contents only: copytree would also copy the modes of a read-only skill install.
    for path in sorted(source.rglob("*")):
        target = destination / path.relative_to(source)
        if path.is_dir():
            target.mkdir(exist_ok=True)
        else:
            target.write_bytes(path.read_bytes())


def load_flow(directory: Path) -> Flow:
    path = directory / FLOW_FILE
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise DevflowError(f"缺少 {path}。") from error
    except json.JSONDecodeError as error:
        raise DevflowError(f"{FLOW_FILE} 不是有效的 JSON：{error}") from error
    if not isinstance(raw, dict) or not isinstance(raw.get("stages"), list):
        raise DevflowError(f"{FLOW_FILE} 的顶层必须是含 stages 列表的对象。")
    routes = raw.get("routes", [])
    if not isinstance(routes, list):
        raise DevflowError(f"{FLOW_FILE} 的 routes 必须是列表。")
    return Flow(
        stages=[_parse_stage(item, index) for index, item in enumerate(raw["stages"], 1)],
        routes=[_parse_route(item, index) for index, item in enumerate(routes, 1)],
    )


def _parse_stage(item: object, index: int) -> Stage:
    expected = {
        "id": str, "title": str, "summary": str,
        "enabled": bool, "confirm": bool, "on_failure": (str, type(None)),
    }
    if not isinstance(item, dict):
        raise DevflowError(f"{FLOW_FILE} 的第 {index} 个环节不是对象。")
    for key, kind in expected.items():
        if not isinstance(item.get(key), kind):
            raise DevflowError(f"{FLOW_FILE} 的第 {index} 个环节缺少字段 {key}，或者类型不对。")
    # The id names a directory under stages/, so it is checked before any path is built from it.
    if not STAGE_ID.fullmatch(item["id"]):
        raise DevflowError(
            f"{FLOW_FILE} 的第 {index} 个环节 id {item['id']!r} 只能包含小写字母、数字和连字符，并以字母开头。"
        )
    return Stage(**{key: item[key] for key in expected})


def _parse_route(item: object, index: int) -> Route:
    expected = {"id": str, "title": str, "summary": str, "stages": list}
    if not isinstance(item, dict):
        raise DevflowError(f"{FLOW_FILE} 的第 {index} 个任务类型不是对象。")
    for key, kind in expected.items():
        if not isinstance(item.get(key), kind):
            raise DevflowError(f"{FLOW_FILE} 的第 {index} 个任务类型缺少字段 {key}，或者类型不对。")
    if not all(isinstance(stage_id, str) for stage_id in item["stages"]):
        raise DevflowError(f"{FLOW_FILE} 的第 {index} 个任务类型的 stages 只能包含环节 id。")
    if not STAGE_ID.fullmatch(item["id"]):
        raise DevflowError(
            f"{FLOW_FILE} 的第 {index} 个任务类型 id {item['id']!r} 只能包含小写字母、数字和连字符，并以字母开头。"
        )
    return Route(**{key: item[key] for key in expected})


def write_flow(directory: Path, flow: Flow) -> None:
    data: dict[str, object] = {"stages": [asdict(stage) for stage in flow.stages]}
    if flow.routes:
        data["routes"] = [asdict(route) for route in flow.routes]
    text = json.dumps(data, ensure_ascii=False, indent=2)
    (directory / FLOW_FILE).write_text(text + "\n", encoding="utf-8")


def enabled(stages: list[Stage]) -> list[Stage]:
    return [stage for stage in stages if stage.enabled]


def failure_target(sequence: list[Stage], stage: Stage) -> Stage | None:
    if stage.on_failure is None or stage not in sequence:
        return None
    earlier = sequence[: sequence.index(stage)]
    return next((s for s in earlier if s.id == stage.on_failure), None)


def route_stages(flow: Flow, route: Route) -> list[Stage]:
    wanted = set(route.stages)
    return [stage for stage in flow.stages if stage.enabled and stage.id in wanted]


def task_types(flow: Flow) -> list[tuple[Route, list[Stage]]]:
    return [(route, route_stages(flow, route)) for route in flow.routes]


def find_route(flow: Flow, route_id: str) -> Route:
    for route in flow.routes:
        if route.id == route_id:
            return route
    raise DevflowError(f"找不到任务类型 {route_id}。")


def find_stage(stages: list[Stage], stage_id: str) -> Stage:
    for stage in stages:
        if stage.id == stage_id:
            return stage
    raise DevflowError(f"找不到环节 {stage_id}。")


def stage_doc(directory: Path, stage_id: str) -> Path:
    return directory / "stages" / stage_id / STAGE_FILE


def plugin_dir(directory: Path, stage_id: str) -> Path:
    return directory / "stages" / stage_id / "plugins"


def plugins(directory: Path, stage_id: str) -> list[Plugin]:
    folder = plugin_dir(directory, stage_id)
    if not folder.is_dir():
        return []
    return [
        Plugin(name=path.name, path=path, title=_title(path))
        for path in sorted(folder.glob("*.md"))
        if path.is_file() and not path.name.startswith(".")
    ]


def _title(path: Path) -> str:
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return path.stem


def placeholders(path: Path) -> int:
    return len(PLACEHOLDER.findall(path.read_text(encoding="utf-8")))


def problems(directory: Path) -> list[str]:
    try:
        flow = load_flow(directory)
    except DevflowError as error:
        return [str(error)]
    stages = flow.stages
    found = []
    ids = [stage.id for stage in stages]
    for stage in stages:
        if ids.count(stage.id) > 1:
            found.append(f"环节 id {stage.id} 重复。")
        if not stage.title.strip():
            found.append(f"环节 {stage.id} 没有名称。")
        if not stage_doc(directory, stage.id).is_file():
            found.append(f"环节 {stage.id} 缺少说明文件 stages/{stage.id}/{STAGE_FILE}。")
    if not enabled(stages):
        found.append("至少需要启用一个环节。")
    for stage in enabled(stages):
        if stage.on_failure is not None and failure_target(enabled(stages), stage) is None:
            found.append(
                f"「{stage.title}」（{stage.id}）未通过时回到的环节 {stage.on_failure} "
                "不在它之前，或者没有启用。"
            )
        doc = stage_doc(directory, stage.id)
        if doc.is_file() and placeholders(doc):
            found.append(f"「{stage.title}」的说明还有 {placeholders(doc)} 处待填写（{{{{…}}}}）。")
        for plugin in plugins(directory, stage.id):
            count = placeholders(plugin.path)
            if count:
                found.append(f"「{stage.title}」的插件 {plugin.name} 还有 {count} 处待填写（{{{{…}}}}）。")
    return found + _route_problems(flow)


def _route_problems(flow: Flow) -> list[str]:
    if not flow.routes:
        return []
    found = []
    route_ids = [route.id for route in flow.routes]
    stage_ids = {stage.id for stage in flow.stages}
    active = enabled(flow.stages)
    for route, sequence in task_types(flow):
        if route_ids.count(route.id) > 1:
            found.append(f"任务类型 id {route.id} 重复。")
        if not route.title.strip():
            found.append(f"任务类型 {route.id} 没有名称。")
        for stage_id in route.stages:
            if stage_id not in stage_ids:
                found.append(f"任务类型「{route.title}」包含不存在的环节 {stage_id}。")
        if not sequence:
            found.append(f"任务类型「{route.title}」没有启用的环节。")
        for stage in sequence:
            target = failure_target(active, stage)
            if target is not None and target not in sequence:
                found.append(
                    f"任务类型「{route.title}」包含「{stage.title}」，但它未通过时回到的「{target.title}」"
                    f"不在这类任务中。把「{target.title}」加入这类任务，或者修改「{stage.title}」未通过时回到的环节。"
                )
    covered = {stage_id for route in flow.routes for stage_id in route.stages}
    for stage in active:
        if stage.id not in covered:
            found.append(f"环节「{stage.title}」已启用，但不属于任何任务类型。把它加入某类任务，或者停用它。")
    return found


def update_stage(
    directory: Path,
    stage_id: str,
    title: str,
    summary: str,
    is_enabled: bool,
    confirm: bool,
    on_failure: str | None,
) -> None:
    flow = load_flow(directory)
    stage = find_stage(flow.stages, stage_id)
    stage.title = title.strip()
    stage.summary = " ".join(summary.split())
    stage.enabled = is_enabled
    stage.confirm = confirm
    stage.on_failure = on_failure or None
    write_flow(directory, flow)


def _ordered_stage_ids(flow: Flow, chosen: list[str]) -> list[str]:
    wanted = set(chosen)
    return [stage.id for stage in flow.stages if stage.id in wanted]


def update_route(directory: Path, route_id: str, title: str, summary: str, stage_ids: list[str]) -> None:
    flow = load_flow(directory)
    route = find_route(flow, route_id)
    route.title = title.strip()
    route.summary = " ".join(summary.split())
    route.stages = _ordered_stage_ids(flow, stage_ids)
    write_flow(directory, flow)


def create_route(directory: Path, title: str, summary: str, stage_ids: list[str]) -> str:
    flow = load_flow(directory)
    taken = {route.id for route in flow.routes}
    route_id = next(f"type-{number}" for number in range(1, len(taken) + 2) if f"type-{number}" not in taken)
    flow.routes.append(
        Route(
            id=route_id,
            title=title.strip(),
            summary=" ".join(summary.split()),
            stages=_ordered_stage_ids(flow, stage_ids),
        )
    )
    write_flow(directory, flow)
    return route_id


def delete_route(directory: Path, route_id: str) -> None:
    flow = load_flow(directory)
    flow.routes.remove(find_route(flow, route_id))
    write_flow(directory, flow)


def normalize(body: str) -> str:
    text = body.replace("\r\n", "\n").replace("\r", "\n")
    return text if text.endswith("\n") else text + "\n"


def write_stage_doc(directory: Path, stage_id: str, body: str) -> None:
    find_stage(load_flow(directory).stages, stage_id)
    stage_doc(directory, stage_id).write_text(normalize(body), encoding="utf-8")


def plugin_file_name(name: str) -> str:
    stem = name.strip().removesuffix(".md")
    valid = (
        0 < len(stem) <= 48
        and not stem.startswith(("-", "_"))
        and all(char.isalnum() or char in "-_" for char in stem)
    )
    if not valid:
        raise DevflowError("插件文件名只能包含字母、数字、汉字、连字符和下划线，最长 48 个字符。")
    return f"{stem}.md"


def _plugin_path(directory: Path, stage_id: str, name: str) -> Path:
    find_stage(load_flow(directory).stages, stage_id)
    return plugin_dir(directory, stage_id) / plugin_file_name(name)


def create_plugin(directory: Path, stage_id: str, name: str, body: str) -> str:
    path = _plugin_path(directory, stage_id, name)
    if path.exists():
        raise DevflowError(f"插件 {path.name} 已存在。")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(normalize(body), encoding="utf-8")
    return path.name


def update_plugin(directory: Path, stage_id: str, name: str, body: str) -> None:
    path = _plugin_path(directory, stage_id, name)
    if not path.is_file():
        raise DevflowError(f"找不到插件 {path.name}。")
    path.write_text(normalize(body), encoding="utf-8")


def delete_plugin(directory: Path, stage_id: str, name: str) -> None:
    path = _plugin_path(directory, stage_id, name)
    if not path.is_file():
        raise DevflowError(f"找不到插件 {path.name}。")
    path.unlink()


def plugin_templates(stage_id: str) -> list[PluginTemplate]:
    root = ASSETS / "plugins"
    recommended = [COMMON_TEMPLATES, stage_id]
    others = sorted(path.name for path in root.iterdir() if path.is_dir() and path.name not in recommended)
    found = []
    for group in recommended + others:
        for path in sorted((root / group).glob("*.md")):
            found.append(
                PluginTemplate(
                    key=f"{group}/{path.name}",
                    title=_title(path),
                    path=path,
                    recommended=group in recommended,
                )
            )
    return found


def add_plugin_from_template(directory: Path, stage_id: str, key: str) -> str:
    template = next((t for t in plugin_templates(stage_id) if t.key == key), None)
    if template is None:
        raise DevflowError(f"环节 {stage_id} 没有插件模板 {key}。")
    stem = template.path.stem
    existing = {plugin.name for plugin in plugins(directory, stage_id)}
    name = next(
        candidate
        for candidate in [f"{stem}.md", *(f"{stem}-{n}.md" for n in range(2, 100))]
        if candidate not in existing
    )
    return create_plugin(directory, stage_id, name, template.path.read_text(encoding="utf-8"))
