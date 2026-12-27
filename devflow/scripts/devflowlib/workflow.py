from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .storage import ASSETS, DevflowError

FLOW_FILE, STAGE_FILE = "flow.json", "STAGE.md"
STAGE_ID = re.compile(r"[a-z][a-z0-9-]{0,31}")
PLACEHOLDER = re.compile(r"\{\{.*?\}\}", re.DOTALL)
STAGE_SCHEMA = {"id": str, "title": str, "summary": str, "enabled": bool, "confirm": bool, "on_failure": (str, type(None))}
ROUTE_SCHEMA = {"id": str, "title": str, "summary": str, "stages": list}


def _parse(item: object, index: int, label: str, schema: dict[str, object]) -> dict[str, Any]:
    if not isinstance(item, dict):
        raise DevflowError(f"{FLOW_FILE} 的第 {index} 个{label}不是对象。")
    for key, kind in schema.items():
        if key not in item or not isinstance(item[key], kind):
            raise DevflowError(f"{FLOW_FILE} 的第 {index} 个{label}缺少字段 {key}，或者类型不对。")
    # The id names a directory under stages/, so it is checked before any path is built from it.
    if not STAGE_ID.fullmatch(item["id"]):
        raise DevflowError(f"{FLOW_FILE} 的第 {index} 个{label} id {item['id']!r} 只能包含小写字母、数字和连字符，并以字母开头。")
    if "stages" in schema and not all(isinstance(s, str) for s in item["stages"]):
        raise DevflowError(f"{FLOW_FILE} 的第 {index} 个{label}的 stages 只能包含环节 id。")
    return {key: item[key] for key in schema}


def load_flow(directory: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    path = directory / FLOW_FILE
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise DevflowError(f"缺少 {path}。") from error
    except json.JSONDecodeError as error:
        raise DevflowError(f"{FLOW_FILE} 不是有效的 JSON：{error}") from error
    if not isinstance(raw, dict) or not isinstance(raw.get("stages"), list):
        raise DevflowError(f"{FLOW_FILE} 的顶层必须是含 stages 列表的对象。")
    if not isinstance(routes := raw.get("routes", []), list):
        raise DevflowError(f"{FLOW_FILE} 的 routes 必须是列表。")
    return (
        [_parse(x, i, "环节", STAGE_SCHEMA) for i, x in enumerate(raw["stages"], 1)],
        [_parse(x, i, "任务类型", ROUTE_SCHEMA) for i, x in enumerate(routes, 1)],
    )


def failure_target(sequence: list[dict[str, Any]], stage: dict[str, Any]) -> dict[str, Any] | None:
    if stage["on_failure"] is None or stage not in sequence:
        return None
    return next((s for s in sequence[: sequence.index(stage)] if s["id"] == stage["on_failure"]), None)


def failure_return(active: list[dict[str, Any]], sequence: list[dict[str, Any]], stage: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]] | None:
    if (target := failure_target(active, stage)) is None:
        return None
    # A return to a stage this task type skips brings back every enabled stage between the two.
    path = sequence if target in sequence and stage in sequence else active
    return target, path[path.index(target) + 1 : path.index(stage)]


def _find(items: list[dict[str, Any]], item_id: str, label: str) -> dict[str, Any]:
    if found := next((x for x in items if x["id"] == item_id), None):
        return found
    raise DevflowError(f"找不到{label} {item_id}。")


def stage_doc(directory: Path, stage_id: str) -> Path:
    return directory / "stages" / stage_id / STAGE_FILE


def markdown_title(path: Path) -> str:
    with path.open(encoding="utf-8") as stream:
        first = stream.readline()
    return first[2:].strip() if first.startswith("# ") else path.stem


def plugins(directory: Path, stage_id: str) -> list[tuple[str, Path, str]]:
    folder = directory / "stages" / stage_id / "plugins"
    return [(p.name, p, markdown_title(p)) for p in sorted(folder.glob("*.md")) if p.is_file() and not p.name.startswith(".")] if folder.is_dir() else []


def placeholders(path: Path) -> int:
    return len(PLACEHOLDER.findall(path.read_text(encoding="utf-8")))


def problems(directory: Path) -> list[str]:
    try:
        stages, routes = load_flow(directory)
    except DevflowError as error:
        return [str(error)]
    stage_ids, active = [s["id"] for s in stages], [s for s in stages if s["enabled"]]
    found = [
        *(f"环节 id {s['id']} 重复。" for s in stages if stage_ids.count(s["id"]) > 1),
        *(f"环节 {s['id']} 没有名称。" for s in stages if not s["title"].strip()),
        *(f"环节 {s['id']} 缺少说明文件 stages/{s['id']}/{STAGE_FILE}。" for s in stages if not stage_doc(directory, s["id"]).is_file()),
        *(["至少需要启用一个环节。"] if not active else []),
        *(f"「{s['title']}」（{s['id']}）未通过时回到的环节 {s['on_failure']} 不在它之前，或者没有启用。" for s in active if s["on_failure"] is not None and failure_target(active, s) is None),
        *(f"「{s['title']}」的说明还有 {c} 处待填写（{{{{…}}}}）。" for s in active if (doc := stage_doc(directory, s["id"])).is_file() and (c := placeholders(doc))),
        *(f"「{s['title']}」的插件 {name} 还有 {c} 处待填写（{{{{…}}}}）。" for s in active for name, p, _ in plugins(directory, s["id"]) if (c := placeholders(p))),
    ]
    if not routes:
        return found
    route_ids, known, covered = [r["id"] for r in routes], set(stage_ids), {sid for r in routes for sid in r["stages"]}
    return found + [
        *(f"任务类型 id {r['id']} 重复。" for r in routes if route_ids.count(r["id"]) > 1),
        *(f"任务类型 {r['id']} 没有名称。" for r in routes if not r["title"].strip()),
        *(f"任务类型「{r['title']}」包含不存在的环节 {sid}。" for r in routes for sid in r["stages"] if sid not in known),
        *(f"任务类型「{r['title']}」没有启用的环节。" for r in routes if not any(s["id"] in set(r["stages"]) for s in active)),
        *(f"环节「{s['title']}」已启用，但不属于任何任务类型。把它加入某类任务，或者停用它。" for s in active if s["id"] not in covered),
    ]


def _write_md(path: Path, body: str) -> None:
    text = body.replace("\r\n", "\n").replace("\r", "\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")


def apply_edit(directory: Path, action: str, form: dict[str, str], stage_ids: list[str] | None = None) -> None:
    stages, routes = load_flow(directory)
    if action == "stage":
        _find(stages, form.get("stage", ""), "环节").update(
            title=form.get("title", "").strip(), summary=" ".join(form.get("summary", "").split()),
            enabled="enabled" in form, confirm="confirm" in form, on_failure=form.get("on_failure") or None,
        )
    elif action == "route":
        op = form.get("op", "")
        if op == "delete":
            routes.remove(_find(routes, form.get("route", ""), "任务类型"))
        elif op in ("create", "update"):
            wanted = set(stage_ids or [])
            ordered = [s["id"] for s in stages if s["id"] in wanted]
            if unknown := wanted.difference(ordered):
                raise DevflowError("找不到环节：" + "、".join(sorted(unknown)))
            fields = {"title": form.get("title", "").strip(), "summary": " ".join(form.get("summary", "").split()), "stages": ordered}
            if op == "update":
                _find(routes, form.get("route", ""), "任务类型").update(fields)
            else:
                taken = {r["id"] for r in routes}
                routes.append({"id": next(f"type-{n}" for n in range(1, len(taken) + 2) if f"type-{n}" not in taken), **fields})
        else:
            raise DevflowError(f"未知的任务类型操作：{op}")
    elif action == "doc":
        stage_id = form.get("stage", "")
        _find(stages, stage_id, "环节")
        _write_md(stage_doc(directory, stage_id), form.get("body", ""))
        return
    elif action == "plugin":
        stage_id, op = form.get("stage", ""), form.get("op", "")
        if op == "template":
            add_plugin_from_template(directory, stage_id, form.get("template", ""))
            return
        _find(stages, stage_id, "环节")
        stem = form.get("name", "").strip().removesuffix(".md")
        if not (0 < len(stem) <= 48 and not stem.startswith(("-", "_")) and all(c.isalnum() or c in "-_" for c in stem)):
            raise DevflowError("插件文件名只能包含字母、数字、汉字、连字符和下划线，最长 48 个字符。")
        path = directory / "stages" / stage_id / "plugins" / f"{stem}.md"
        if op == "create":
            if path.exists():
                raise DevflowError(f"插件 {path.name} 已存在。")
            _write_md(path, form.get("body", ""))
        elif op in ("update", "delete"):
            if not path.is_file():
                raise DevflowError(f"找不到插件 {path.name}。")
            path.unlink() if op == "delete" else _write_md(path, form.get("body", ""))
        else:
            raise DevflowError(f"未知的插件操作：{op}")
        return
    data: dict[str, Any] = {"stages": stages, **({"routes": routes} if routes else {})}
    (directory / FLOW_FILE).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def install_template(destination: Path) -> None:
    source = ASSETS / "template"
    destination.mkdir(parents=True)
    # Copy contents only: copytree would also copy the modes of a read-only skill install.
    for path in sorted(source.rglob("*")):
        target = destination / path.relative_to(source)
        target.mkdir(exist_ok=True) if path.is_dir() else target.write_bytes(path.read_bytes())


def plugin_templates(stage_id: str) -> list[tuple[str, str, Path, bool]]:
    root, rec = ASSETS / "plugins", list(dict.fromkeys(("common", stage_id)))
    groups = {p.name: p for p in root.iterdir() if p.is_dir() and not p.is_symlink()}
    order = [g for g in rec if g in groups] + sorted(groups.keys() - set(rec))
    return [(f"{g}/{p.name}", markdown_title(p), p, g in rec) for g in order for p in sorted(groups[g].glob("*.md"))]


def add_plugin_from_template(directory: Path, stage_id: str, key: str) -> Path:
    _find(load_flow(directory)[0], stage_id, "环节")
    if (template := next((t for t in plugin_templates(stage_id) if t[0] == key), None)) is None:
        raise DevflowError(f"环节 {stage_id} 没有插件模板 {key}。")
    stem, existing = template[2].stem, {name.casefold() for name, _, _ in plugins(directory, stage_id)}
    name = next(n for n in (f"{stem}.md", *(f"{stem}-{i}.md" for i in range(2, len(existing) + 3))) if n.casefold() not in existing)
    path = directory / "stages" / stage_id / "plugins" / name
    _write_md(path, template[2].read_text(encoding="utf-8"))
    return path
