from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .storage import ASSETS, DevflowError

FLOW_FILE = "flow.json"
STAGE_FILE = "STAGE.md"
STAGE_ID = re.compile(r"[a-z][a-z0-9-]{0,31}")
PLACEHOLDER = re.compile(r"\{\{.*?\}\}", re.DOTALL)
STAGE_SCHEMA = {"id": str, "title": str, "summary": str, "enabled": bool, "confirm": bool, "on_failure": (str, type(None))}
ROUTE_SCHEMA = {"id": str, "title": str, "summary": str, "stages": list}
ADMISSION_MODES = {"always", "never", "when"}
UNKNOWN_POLICIES = {"block", "report"}


def _parse_admission(item: object, index: int, label: str) -> dict[str, Any]:
    if not isinstance(item, dict):
        raise DevflowError(f"{FLOW_FILE} 的第 {index} 个{label}的 admission 必须是对象。")
    unknown = set(item).difference({"mode", "requires", "evidence", "on_unknown"})
    if unknown:
        raise DevflowError(f"{FLOW_FILE} 的第 {index} 个{label}的 admission 含有未知字段：{', '.join(sorted(unknown))}。")
    mode = item.get("mode")
    if not isinstance(mode, str) or mode not in ADMISSION_MODES:
        raise DevflowError(f"{FLOW_FILE} 的第 {index} 个{label}的 admission.mode 必须是 always、never 或 when。")
    requires = item.get("requires", [])
    if not isinstance(requires, list) or not all(isinstance(key, str) and key for key in requires):
        raise DevflowError(f"{FLOW_FILE} 的第 {index} 个{label}的 admission.requires 必须是非空字符串列表。")
    if len(set(requires)) != len(requires):
        raise DevflowError(f"{FLOW_FILE} 的第 {index} 个{label}的 admission.requires 不能重复。")
    evidence = item.get("evidence", {})
    if not isinstance(evidence, dict) or not all(isinstance(key, str) and key for key in evidence):
        raise DevflowError(f"{FLOW_FILE} 的第 {index} 个{label}的 admission.evidence 必须是 JSON 对象。")
    if set(requires) != set(evidence):
        raise DevflowError(f"{FLOW_FILE} 的第 {index} 个{label}的 admission.requires 必须与 evidence 的键完全一致。")
    on_unknown = item.get("on_unknown", "block")
    if not isinstance(on_unknown, str) or on_unknown not in UNKNOWN_POLICIES:
        raise DevflowError(f"{FLOW_FILE} 的第 {index} 个{label}的 admission.on_unknown 必须是 block 或 report。")
    if mode == "when" and not requires:
        raise DevflowError(f"{FLOW_FILE} 的第 {index} 个{label}为 when 时，admission.requires 不能为空。")
    return {"mode": mode, "requires": requires, "evidence": evidence, "on_unknown": on_unknown}


def _admission_values_equal(expected: object, actual: object) -> bool:
    if isinstance(expected, bool) or isinstance(actual, bool):
        return isinstance(expected, bool) and isinstance(actual, bool) and expected == actual
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        return expected == actual
    if isinstance(expected, dict) or isinstance(actual, dict):
        return (
            isinstance(expected, dict)
            and isinstance(actual, dict)
            and expected.keys() == actual.keys()
            and all(_admission_values_equal(expected[key], actual[key]) for key in expected)
        )
    if isinstance(expected, list) or isinstance(actual, list):
        return (
            isinstance(expected, list)
            and isinstance(actual, list)
            and len(expected) == len(actual)
            and all(_admission_values_equal(wanted, found) for wanted, found in zip(expected, actual))
        )
    return type(expected) is type(actual) and expected == actual


def evaluate_admission(stage: dict[str, Any], evidence: dict[str, Any]) -> tuple[str, list[str]]:
    admission = stage.get("admission")
    if admission is None:
        return "allowed", ["未配置条件门，按旧流程允许进入。"]
    mode = admission["mode"]
    if mode == "always":
        return "allowed", ["条件门设置为 always，允许进入。"]
    if mode == "never":
        return "denied", ["条件门设置为 never，拒绝进入。"]
    missing = [key for key in admission["requires"] if key not in evidence]
    if missing:
        policy = admission["on_unknown"]
        action = "阻断" if policy == "block" else "报告并保持未允许"
        return "unknown", [f"证据缺少键：{', '.join(missing)}；on_unknown={policy}，{action}。"]
    mismatched = [
        key for key in admission["requires"]
        if not _admission_values_equal(admission["evidence"][key], evidence[key])
    ]
    if mismatched:
        return "denied", [f"证据键不匹配：{', '.join(mismatched)}。"]
    return "allowed", ["条件门所需证据全部匹配，允许进入。"]


def _parse(item: object, index: int, label: str, schema: dict[str, object]) -> dict[str, Any]:
    if not isinstance(item, dict):
        raise DevflowError(f"{FLOW_FILE} 的第 {index} 个{label}不是对象。")
    for key, kind in schema.items():
        if key not in item or not isinstance(item[key], kind):
            raise DevflowError(f"{FLOW_FILE} 的第 {index} 个{label}缺少字段 {key}，或者类型不对。")
    # The id names a directory under stages/, so it is checked before any path is built from it.
    if not STAGE_ID.fullmatch(item["id"]):
        raise DevflowError(f"{FLOW_FILE} 的第 {index} 个{label} id {item['id']!r} 只能包含小写字母、数字和连字符，并以字母开头。")
    if "stages" in schema and not all(isinstance(stage_id, str) for stage_id in item["stages"]):
        raise DevflowError(f"{FLOW_FILE} 的第 {index} 个{label}的 stages 只能包含环节 id。")
    parsed = {key: item[key] for key in schema}
    if "admission" in item:
        parsed["admission"] = _parse_admission(item["admission"], index, label)
    return parsed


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
        [_parse(item, i, "环节", STAGE_SCHEMA) for i, item in enumerate(raw["stages"], 1)],
        [_parse(item, i, "任务类型", ROUTE_SCHEMA) for i, item in enumerate(routes, 1)],
    )


def failure_target(sequence: list[dict[str, Any]], stage: dict[str, Any]) -> dict[str, Any] | None:
    if stage["on_failure"] is None or stage not in sequence:
        return None
    return next((item for item in sequence[: sequence.index(stage)] if item["id"] == stage["on_failure"]), None)


def failure_return(active: list[dict[str, Any]], sequence: list[dict[str, Any]], stage: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]] | None:
    if (target := failure_target(active, stage)) is None:
        return None
    # A return to a stage this task type skips brings back every enabled stage between the two.
    path = sequence if target in sequence and stage in sequence else active
    return target, path[path.index(target) + 1 : path.index(stage)]


def _find(items: list[dict[str, Any]], item_id: str, label: str) -> dict[str, Any]:
    if found := next((item for item in items if item["id"] == item_id), None):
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
    if not folder.is_dir():
        return []
    return [
        (path.name, path, markdown_title(path))
        for path in sorted(folder.glob("*.md"))
        if path.is_file() and not path.name.startswith(".")
    ]


def placeholders(path: Path) -> int:
    return len(PLACEHOLDER.findall(path.read_text(encoding="utf-8")))


def problems(directory: Path) -> list[str]:
    try:
        stages, routes = load_flow(directory)
    except DevflowError as error:
        return [str(error)]
    stage_ids = [stage["id"] for stage in stages]
    active = [stage for stage in stages if stage["enabled"]]
    found: list[str] = []
    for dup_id in dict.fromkeys(stage_id for stage_id in stage_ids if stage_ids.count(stage_id) > 1):
        found.append(f"环节 id {dup_id} 重复。")
    for stage in stages:
        if not stage["title"].strip():
            found.append(f"环节 {stage['id']} 没有名称。")
        if not stage_doc(directory, stage["id"]).is_file():
            found.append(f"环节 {stage['id']} 缺少说明文件 stages/{stage['id']}/{STAGE_FILE}。")
    if not active:
        found.append("至少需要启用一个环节。")
    for stage in active:
        if stage["on_failure"] is not None and failure_target(active, stage) is None:
            found.append(f"「{stage['title']}」（{stage['id']}）未通过时回到的环节 {stage['on_failure']} 不在它之前，或者没有启用。")
        doc = stage_doc(directory, stage["id"])
        if doc.is_file() and (count := placeholders(doc)):
            found.append(f"「{stage['title']}」的说明还有 {count} 处待填写（{{{{…}}}}）。")
        for name, plugin_path, _ in plugins(directory, stage["id"]):
            if count := placeholders(plugin_path):
                found.append(f"「{stage['title']}」的插件 {name} 还有 {count} 处待填写（{{{{…}}}}）。")
    if not routes:
        return found
    route_ids = [route["id"] for route in routes]
    known = set(stage_ids)
    covered = {stage_id for route in routes for stage_id in route["stages"]}
    for dup_id in dict.fromkeys(route_id for route_id in route_ids if route_ids.count(route_id) > 1):
        found.append(f"任务类型 id {dup_id} 重复。")
    for route in routes:
        if not route["title"].strip():
            found.append(f"任务类型 {route['id']} 没有名称。")
        for stage_id in route["stages"]:
            if stage_id not in known:
                found.append(f"任务类型「{route['title']}」包含不存在的环节 {stage_id}。")
        if not any(stage["id"] in set(route["stages"]) for stage in active):
            found.append(f"任务类型「{route['title']}」没有启用的环节。")
    for stage in active:
        if stage["id"] not in covered:
            found.append(f"环节「{stage['title']}」已启用，但不属于任何任务类型。把它加入某类任务，或者停用它。")
    return found


def _write_md(path: Path, body: str) -> None:
    text = body.replace("\r\n", "\n").replace("\r", "\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")


def _admission_from_form(form: dict[str, str]) -> dict[str, Any] | None:
    mode = form.get("admission_mode", "").strip()
    if not mode:
        return None
    raw_requires = form.get("admission_requires", "").strip()
    if raw_requires.startswith("["):
        try:
            requires = json.loads(raw_requires)
        except json.JSONDecodeError as error:
            raise DevflowError(f"条件门 requires 不是有效的 JSON 数组：{error}") from error
        if not isinstance(requires, list):
            raise DevflowError("条件门 requires 必须是 JSON 数组。")
    else:
        requires = [key.strip() for key in raw_requires.split(",") if key.strip()]
    try:
        evidence = json.loads(form.get("admission_evidence", "{}"))
    except json.JSONDecodeError as error:
        raise DevflowError(f"条件门 evidence 不是有效的 JSON：{error}") from error
    return _parse_admission(
        {"mode": mode, "requires": requires, "evidence": evidence, "on_unknown": form.get("admission_on_unknown", "block")},
        0,
        "表单中的环节",
    )


def _edit_stage(stages: list[dict[str, Any]], form: dict[str, str]) -> None:
    stage = _find(stages, form.get("stage", ""), "环节")
    stage.update(
        title=form.get("title", "").strip(),
        summary=" ".join(form.get("summary", "").split()),
        enabled="enabled" in form,
        confirm="confirm" in form,
        on_failure=form.get("on_failure") or None,
    )
    if "admission_mode" in form:
        if (admission := _admission_from_form(form)) is None:
            stage.pop("admission", None)
        else:
            stage["admission"] = admission


def _edit_route(stages: list[dict[str, Any]], routes: list[dict[str, Any]], form: dict[str, str], stage_ids: list[str] | None) -> None:
    operation = form.get("op", "")
    if operation == "delete":
        routes.remove(_find(routes, form.get("route", ""), "任务类型"))
        return
    if operation not in ("create", "update"):
        raise DevflowError(f"未知的任务类型操作：{operation}")
    wanted = set(stage_ids or [])
    ordered = [stage["id"] for stage in stages if stage["id"] in wanted]
    if unknown := wanted.difference(ordered):
        raise DevflowError("找不到环节：" + "、".join(sorted(unknown)))
    fields = {"title": form.get("title", "").strip(), "summary": " ".join(form.get("summary", "").split()), "stages": ordered}
    if operation == "update":
        _find(routes, form.get("route", ""), "任务类型").update(fields)
    else:
        taken = {route["id"] for route in routes}
        new_id = next(f"type-{number}" for number in range(1, len(taken) + 2) if f"type-{number}" not in taken)
        routes.append({"id": new_id, **fields})


def _edit_plugin(directory: Path, stages: list[dict[str, Any]], form: dict[str, str]) -> None:
    stage_id = form.get("stage", "")
    operation = form.get("op", "")
    if operation == "template":
        add_plugin_from_template(directory, stage_id, form.get("template", ""))
        return
    _find(stages, stage_id, "环节")
    stem = form.get("name", "").strip().removesuffix(".md")
    if not (0 < len(stem) <= 48 and not stem.startswith(("-", "_")) and all(ch.isalnum() or ch in "-_" for ch in stem)):
        raise DevflowError("插件文件名只能包含字母、数字、汉字、连字符和下划线，最长 48 个字符。")
    path = directory / "stages" / stage_id / "plugins" / f"{stem}.md"
    if operation == "create":
        if path.exists():
            raise DevflowError(f"插件 {path.name} 已存在。")
        _write_md(path, form.get("body", ""))
    elif operation in ("update", "delete"):
        if not path.is_file():
            raise DevflowError(f"找不到插件 {path.name}。")
        if operation == "delete":
            path.unlink()
        else:
            _write_md(path, form.get("body", ""))
    else:
        raise DevflowError(f"未知的插件操作：{operation}")


def apply_edit(directory: Path, action: str, form: dict[str, str], stage_ids: list[str] | None = None) -> None:
    stages, routes = load_flow(directory)
    if action == "stage":
        _edit_stage(stages, form)
    elif action == "route":
        _edit_route(stages, routes, form, stage_ids)
    elif action == "doc":
        stage_id = form.get("stage", "")
        _find(stages, stage_id, "环节")
        _write_md(stage_doc(directory, stage_id), form.get("body", ""))
        return
    elif action == "plugin":
        _edit_plugin(directory, stages, form)
        return
    else:
        raise DevflowError(f"未知的编辑操作：{action}")
    data: dict[str, Any] = {"stages": stages, **({"routes": routes} if routes else {})}
    (directory / FLOW_FILE).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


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


def plugin_templates(stage_id: str) -> list[tuple[str, str, Path, bool]]:
    root = ASSETS / "plugins"
    recommended = list(dict.fromkeys(("common", stage_id)))
    groups = {path.name: path for path in root.iterdir() if path.is_dir() and not path.is_symlink()}
    order = [group for group in recommended if group in groups] + sorted(groups.keys() - set(recommended))
    return [(f"{group}/{path.name}", markdown_title(path), path, group in recommended) for group in order for path in sorted(groups[group].glob("*.md"))]


def add_plugin_from_template(directory: Path, stage_id: str, key: str) -> Path:
    _find(load_flow(directory)[0], stage_id, "环节")
    if (template := next((item for item in plugin_templates(stage_id) if item[0] == key), None)) is None:
        raise DevflowError(f"环节 {stage_id} 没有插件模板 {key}。")
    stem = template[2].stem
    existing = {name.casefold() for name, _, _ in plugins(directory, stage_id)}
    candidates = (f"{stem}.md", *(f"{stem}-{index}.md" for index in range(2, len(existing) + 3)))
    name = next(candidate for candidate in candidates if candidate.casefold() not in existing)
    path = directory / "stages" / stage_id / "plugins" / name
    _write_md(path, template[2].read_text(encoding="utf-8"))
    return path
