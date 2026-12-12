from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .gitrepo import DevflowError
from .skillfiles import ASSETS
from .workflow import create_plugin, markdown_title, plugins

COMMON_TEMPLATES = "common"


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
                    title=markdown_title(path),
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
