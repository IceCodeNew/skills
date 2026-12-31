from __future__ import annotations

import json
import math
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
ADMISSION_MODES = {"always", "never", "when", "any"}
MAX_ADMISSION_CLAUSES = 32
SHARED_STAGE_KEY = "_shared"
PREDICATE_KEY = "$"
NUMERIC_OPS = {">", ">=", "<", "<="}
FIELD_OPS = {"eq_field", "ne_field"}
VALUE_OPS = {"==", "!="}
PREDICATE_OPS = VALUE_OPS | NUMERIC_OPS | FIELD_OPS


def _is_finite_number(value: object) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, float) and math.isfinite(value)


def _check_finite_json(value: object, prefix: str) -> None:
    stack: list[object] = [value]
    while stack:
        current = stack.pop()
        if isinstance(current, float) and not math.isfinite(current):
            raise DevflowError(f"{prefix} 包含非有限数值。")
        if isinstance(current, dict):
            stack.extend(current.values())
        elif isinstance(current, list):
            stack.extend(current)


def _strict_float(token: str) -> float:
    val = float(token)
    if not math.isfinite(val):
        raise DevflowError(f"不允许非有限 JSON 数值：{token}。")
    return val


def parse_strict_json(text: str) -> Any:
    try:
        return json.loads(text, parse_constant=_strict_float, parse_float=_strict_float)
    except json.JSONDecodeError:
        raise
    except (RecursionError, ValueError) as error:
        raise DevflowError("JSON 嵌套层数或整数位数超过限制。") from error


def _parse_matcher(value: object, prefix: str) -> object:
    if isinstance(value, dict) and PREDICATE_KEY in value:
        if set(value) != {PREDICATE_KEY}:
            raise DevflowError(f"{prefix} 谓词对象只能包含 {PREDICATE_KEY} 键。")
        spec = value[PREDICATE_KEY]
        if not isinstance(spec, dict) or not spec:
            raise DevflowError(f"{prefix}.{PREDICATE_KEY} 必须是非空对象。")
        for op, operand in spec.items():
            if not isinstance(op, str) or op not in PREDICATE_OPS:
                raise DevflowError(f"{prefix} 包含不支持的谓词运算符 {op!r}（支持：{', '.join(sorted(PREDICATE_OPS))}）。")
            if op in NUMERIC_OPS:
                if not _is_finite_number(operand):
                    raise DevflowError(f"{prefix}.{PREDICATE_KEY}.{op} 必须是有限数值（不能为布尔值）。")
            elif op in FIELD_OPS:
                if not (isinstance(operand, str) and operand and "\n" not in operand and "\r" not in operand):
                    raise DevflowError(f"{prefix}.{PREDICATE_KEY}.{op} 必须是非空单行证据键名。")
            else:
                _check_finite_json(operand, f"{prefix}.{PREDICATE_KEY}.{op}")
        return value
    _check_finite_json(value, prefix)
    return value


def _parse_clause(clause: object, prefix: str) -> dict[str, Any]:
    if not isinstance(clause, dict) or not clause or not all(isinstance(k, str) and k and "\n" not in k and "\r" not in k for k in clause):
        raise DevflowError(f"{prefix} 必须是非空单行键 JSON 对象。")
    for key, val in clause.items():
        _parse_matcher(val, f"{prefix}[{key!r}]")
    return clause


def clause_required_keys(clause: dict[str, Any]) -> list[str]:
    keys: list[str] = []
    for key, matcher in clause.items():
        keys.append(key)
        if isinstance(matcher, dict) and PREDICATE_KEY in matcher:
            for op, operand in matcher[PREDICATE_KEY].items():
                if op in FIELD_OPS:
                    keys.append(operand)
    return list(dict.fromkeys(keys))


def _parse_admission(item: object, prefix: str) -> dict[str, Any]:
    if not isinstance(item, dict) or set(item) - {"mode", "evidence"}:
        raise DevflowError(f"{prefix} 只能包含 mode 和 evidence。")
    mode = item.get("mode")
    if not isinstance(mode, str) or mode not in ADMISSION_MODES:
        raise DevflowError(f"{prefix}.mode 必须是 always、never、when 或 any。")
    if mode in ("always", "never"):
        evidence = item.get("evidence", {})
        if not isinstance(evidence, dict) or evidence:
            raise DevflowError(f"{prefix} 在 mode={mode} 时 evidence 必须为空对象。")
        return {"mode": mode, "evidence": {}}
    if mode == "when":
        return {"mode": mode, "evidence": _parse_clause(item.get("evidence"), f"{prefix}.evidence")}
    clauses = item.get("evidence")
    if not isinstance(clauses, list) or not (1 <= len(clauses) <= MAX_ADMISSION_CLAUSES):
        raise DevflowError(f"{prefix}.evidence 在 mode=any 时必须为包含 1 到 {MAX_ADMISSION_CLAUSES} 个条件组的非空列表。")
    return {"mode": mode, "evidence": [_parse_clause(c, f"{prefix}.evidence[{i}]") for i, c in enumerate(clauses)]}


def _json_equal(a: object, b: object) -> bool:
    stack = [(a, b)]
    while stack:
        x, y = stack.pop()
        if isinstance(x, bool) or isinstance(y, bool):
            if type(x) is not type(y) or x != y:
                return False
        elif isinstance(x, (int, float)) and isinstance(y, (int, float)):
            if x != y:
                return False
        elif isinstance(x, dict) and isinstance(y, dict):
            if x.keys() != y.keys():
                return False
            stack.extend((x[k], y[k]) for k in x)
        elif isinstance(x, list) and isinstance(y, list):
            if len(x) != len(y):
                return False
            stack.extend(zip(x, y))
        elif type(x) is not type(y) or x != y:
            return False
    return True


def _eval_clause(clause: dict[str, Any], evidence: dict[str, Any]) -> tuple[list[str], list[str]]:
    bad: list[str] = []
    missing: list[str] = []
    for key, matcher in clause.items():
        is_pred = isinstance(matcher, dict) and PREDICATE_KEY in matcher
        if key not in evidence:
            missing.append(key)
            if is_pred:
                for op, operand in matcher[PREDICATE_KEY].items():
                    if op in FIELD_OPS and operand not in evidence:
                        missing.append(operand)
            continue
        actual = evidence[key]
        if not is_pred:
            if not _json_equal(matcher, actual):
                bad.append(key)
            continue
        key_bad = False
        key_missing: list[str] = []
        for op, operand in matcher[PREDICATE_KEY].items():
            if op == "==":
                if not _json_equal(actual, operand):
                    key_bad = True
            elif op == "!=":
                if _json_equal(actual, operand):
                    key_bad = True
            elif op in NUMERIC_OPS:
                if not _is_finite_number(actual) or (
                    (op == ">" and not (actual > operand))
                    or (op == ">=" and not (actual >= operand))
                    or (op == "<" and not (actual < operand))
                    or (op == "<=" and not (actual <= operand))
                ):
                    key_bad = True
            elif op in FIELD_OPS:
                if operand not in evidence:
                    key_missing.append(operand)
                else:
                    eq = _json_equal(actual, evidence[operand])
                    if (op == "eq_field" and not eq) or (op == "ne_field" and eq):
                        key_bad = True
        if key_bad:
            bad.append(key)
        else:
            missing.extend(key_missing)
    return list(dict.fromkeys(bad)), list(dict.fromkeys(missing))


def evaluate_admission(stage: dict[str, Any], evidence: dict[str, Any]) -> tuple[str, list[str]]:
    adm = stage.get("admission")
    if adm is None or adm["mode"] == "always":
        return "allowed", ["允许进入。"]
    if adm["mode"] == "never":
        return "denied", ["条件门设置为 never。"]
    if adm["mode"] == "when":
        bad, missing = _eval_clause(adm["evidence"], evidence)
        if bad:
            return "denied", [f"证据不匹配：{', '.join(bad)}。"]
        if missing:
            return "unknown", [f"缺少证据键：{', '.join(missing)}。"]
        return "allowed", ["证据匹配。"]
    unknown_reasons: list[str] = []
    denied_reasons: list[str] = []
    for index, clause in enumerate(adm["evidence"], 1):
        bad, missing = _eval_clause(clause, evidence)
        if not bad and not missing:
            return "allowed", [f"证据匹配（第 {index} 组）。"]
        if not bad:
            unknown_reasons.append(f"第 {index} 组缺少证据键：{', '.join(missing)}。")
        else:
            denied_reasons.append(f"第 {index} 组证据不匹配：{', '.join(bad)}。")
    return ("unknown", unknown_reasons) if unknown_reasons else ("denied", denied_reasons)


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
    if schema is STAGE_SCHEMA and "admission" in item:
        parsed["admission"] = _parse_admission(item["admission"], f"{FLOW_FILE} 第 {index} 个{label}的 admission")
    return parsed


def load_flow(directory: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    path = directory / FLOW_FILE
    try:
        raw = parse_strict_json(path.read_text(encoding="utf-8"))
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


def _plugins_in(folder: Path) -> list[tuple[str, Path, str]]:
    if folder.is_symlink() or not folder.is_dir():
        return []
    return [
        (path.name, path, markdown_title(path))
        for path in sorted(folder.glob("*.md"))
        if path.is_file() and not path.is_symlink() and not path.name.startswith(".")
    ]


def shared_plugins(directory: Path) -> list[tuple[str, Path, str]]:
    return _plugins_in(directory / "plugins")


def plugins(directory: Path, stage_id: str) -> list[tuple[str, Path, str]]:
    return _plugins_in(directory / "stages" / stage_id / "plugins")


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
    for name, plugin_path, _ in shared_plugins(directory):
        if count := placeholders(plugin_path):
            found.append(f"通用插件 {name} 还有 {count} 处待填写（{{{{…}}}}）。")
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


def _write_flow(directory: Path, stages: list[dict[str, Any]], routes: list[dict[str, Any]]) -> None:
    data: dict[str, Any] = {"stages": stages, **({"routes": routes} if routes else {})}
    (directory / FLOW_FILE).write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def _admission_from_form(form: dict[str, str]) -> dict[str, Any] | None:
    mode = form.get("admission_mode", "").strip()
    if not mode:
        return None
    if mode in ("always", "never"):
        return {"mode": mode, "evidence": {}}
    default_raw = "[]" if mode == "any" else "{}"
    try:
        evidence = parse_strict_json(form.get("admission_evidence", "").strip() or default_raw)
    except json.JSONDecodeError as error:
        raise DevflowError(f"条件门 evidence 不是合法 JSON：{error}") from error
    return _parse_admission({"mode": mode, "evidence": evidence}, "表单中的条件门")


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


def add_stage(
    directory: Path,
    stage_id: str,
    title: str,
    *,
    summary: str = "",
    before: str | None = None,
    after: str | None = None,
    enabled: bool = True,
    confirm: bool = False,
    on_failure: str | None = None,
    route_ids: list[str] | None = None,
) -> tuple[Path, bool, bool]:
    stages, routes = load_flow(directory)
    stage_id = stage_id.strip()
    title = title.strip()
    if not STAGE_ID.fullmatch(stage_id):
        raise DevflowError(f"环节 id {stage_id!r} 只能包含小写字母、数字和连字符，并以字母开头。")
    if not title:
        raise DevflowError("环节名称不能为空。")
    if any(s["id"] == stage_id for s in stages):
        raise DevflowError(f"环节 id {stage_id} 已存在。")
    if before is not None and after is not None:
        raise DevflowError("--before 和 --after 不能同时指定。")
    if before is not None:
        index = next((i for i, s in enumerate(stages) if s["id"] == before), None)
        if index is None:
            raise DevflowError(f"找不到环节 {before}。")
    elif after == "_first":
        index = 0
    elif after is not None:
        found_idx = next((i for i, s in enumerate(stages) if s["id"] == after), None)
        if found_idx is None:
            raise DevflowError(f"找不到环节 {after}。")
        index = found_idx + 1
    else:
        index = len(stages)
    clean_summary = " ".join(summary.split())
    stages.insert(
        index,
        {
            "id": stage_id,
            "title": title,
            "summary": clean_summary,
            "enabled": enabled,
            "confirm": confirm,
            "on_failure": on_failure or None,
        },
    )
    if route_ids:
        stage_order = {s["id"]: i for i, s in enumerate(stages)}
        for route_id in dict.fromkeys(route_ids):
            route = _find(routes, route_id, "任务类型")
            if stage_id not in route["stages"]:
                route["stages"] = sorted([*route["stages"], stage_id], key=lambda sid: stage_order.get(sid, len(stages)))
    doc = stage_doc(directory, stage_id)
    if doc.is_symlink() or doc.parent.is_symlink():
        raise DevflowError(f"环节说明路径包含符号链接：{doc}")
    created_doc = not doc.exists()
    created_dir = not doc.parent.exists()
    try:
        if created_doc:
            body = f"# {title}\n\n{clean_summary}\n\n## 完成标准\n\n" if clean_summary else f"# {title}\n\n## 完成标准\n\n"
            _write_md(doc, body)
        _write_flow(directory, stages, routes)
    except BaseException:
        if created_doc and doc.is_file():
            doc.unlink()
        if created_dir:
            try:
                doc.parent.rmdir()
            except OSError:
                pass
        raise
    return doc, created_doc, created_dir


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
    raw_stage = form.get("stage", "")
    is_shared = raw_stage == SHARED_STAGE_KEY
    operation = form.get("op", "")
    if operation == "template":
        add_plugin_from_template(directory, None if is_shared else raw_stage, form.get("template", ""))
        return
    if not is_shared:
        _find(stages, raw_stage, "环节")
    stem = form.get("name", "").strip().removesuffix(".md")
    if not (0 < len(stem) <= 48 and not stem.startswith(("-", "_")) and all(ch.isalnum() or ch in "-_" for ch in stem)):
        raise DevflowError("插件文件名只能包含字母、数字、汉字、连字符和下划线，最长 48 个字符。")
    folder = directory / "plugins" if is_shared else directory / "stages" / raw_stage / "plugins"
    path = folder / f"{stem}.md"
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
    elif action == "add-stage":
        add_stage(
            directory,
            form.get("id", ""),
            form.get("title", ""),
            summary=form.get("summary", ""),
            after=form.get("after") or None,
            enabled="enabled" in form,
            confirm="confirm" in form,
            on_failure=form.get("on_failure") or None,
            route_ids=stage_ids or None,
        )
        return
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
    _write_flow(directory, stages, routes)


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


def plugin_templates(stage_id: str | None) -> list[tuple[str, str, Path, bool]]:
    root = ASSETS / "plugins"
    recommended = ["common"] if stage_id is None else list(dict.fromkeys(("common", stage_id)))
    groups = {path.name: path for path in root.iterdir() if path.is_dir() and not path.is_symlink()}
    order = [group for group in recommended if group in groups] + sorted(groups.keys() - set(recommended))
    return [(f"{group}/{path.name}", markdown_title(path), path, group in recommended) for group in order for path in sorted(groups[group].glob("*.md"))]


def add_plugin_from_template(directory: Path, stage_id: str | None, key: str) -> Path:
    if not directory.is_dir():
        raise DevflowError("没有流程工作副本。先运行 init 或 load。")
    stages, _ = load_flow(directory)
    if stage_id is not None:
        _find(stages, stage_id, "环节")
    if (template := next((item for item in plugin_templates(stage_id) if item[0] == key), None)) is None:
        scope = "通用插件" if stage_id is None else f"环节 {stage_id}"
        raise DevflowError(f"{scope}没有插件模板 {key}。")
    stem = template[2].stem
    current = shared_plugins(directory) if stage_id is None else plugins(directory, stage_id)
    existing = {name.casefold() for name, _, _ in current}
    candidates = (f"{stem}.md", *(f"{stem}-{index}.md" for index in range(2, len(existing) + 3)))
    name = next(candidate for candidate in candidates if candidate.casefold() not in existing)
    folder = directory / "plugins" if stage_id is None else directory / "stages" / stage_id / "plugins"
    path = folder / name
    _write_md(path, template[2].read_text(encoding="utf-8"))
    return path
