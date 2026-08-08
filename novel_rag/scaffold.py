from __future__ import annotations

import copy
import os
import uuid
from pathlib import Path
from typing import Any, Callable

import yaml

from .layout import STORY_DATA_DIRS, SYSTEM_DIRS, shared_registry_root, story_root, validate_story_id


def _load(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    value = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return value if isinstance(value, dict) else {}


def _write(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(
            yaml.safe_dump(value, allow_unicode=True, sort_keys=False, width=120),
            encoding="utf-8",
        )
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def create_story(
    library_root: Path,
    *,
    story_id: str,
    title: str,
    timeline_id: str = "main",
    timeline_name: str = "主世界线",
    language: str = "zh-CN",
    inherit_shared: bool = True,
    step_hook: Callable[[str], None] | None = None,
) -> Path:
    validate_story_id(story_id)
    if not timeline_id.strip():
        raise ValueError("timeline_id 不能为空")
    root = story_root(library_root, story_id)
    if root.exists():
        raise FileExistsError(f"小说目录已存在: {root}")

    catalog_path = library_root / "registry" / "stories.yaml"
    catalog = _load(catalog_path)
    rows = catalog.setdefault("stories", [])
    if any(str(item.get("story_id")) == story_id for item in rows if isinstance(item, dict)):
        raise ValueError(f"story_id 已注册: {story_id}")

    for dirname in STORY_DATA_DIRS:
        directory = root / dirname
        directory.mkdir(parents=True, exist_ok=False)
        (directory / ".gitkeep").write_text("\n", encoding="utf-8")
    for dirname in ("series", "volumes", "chapters", "scenes"):
        directory = root / "outline" / dirname
        directory.mkdir(parents=True, exist_ok=False)
        (directory / ".gitkeep").write_text("\n", encoding="utf-8")
    for dirname in SYSTEM_DIRS:
        directory = root / "system-overrides" / dirname
        directory.mkdir(parents=True, exist_ok=True)
        (directory / ".gitkeep").write_text("\n", encoding="utf-8")
    if step_hook:
        step_hook("story_layout_created")

    registry = root / "registry"
    registry.mkdir(parents=True)
    _write(
        registry / "timelines.yaml",
        {
            "timelines": [
                {
                    "story_id": story_id,
                    "timeline_id": timeline_id,
                    "name": timeline_name,
                    "status": "active",
                }
            ]
        },
    )
    _write(registry / "character-variants.yaml", {"character_variants": []})
    _write(registry / "aliases.yaml", {"aliases": []})
    _write(registry / "version-map.yaml", {"versions": []})

    modules: list[dict[str, Any]] = []
    if inherit_shared:
        defaults = _load(shared_registry_root(library_root) / "module-defaults.yaml").get("modules", [])
        for default in defaults if isinstance(defaults, list) else []:
            if not isinstance(default, dict):
                continue
            item = copy.deepcopy(default)
            item["story_id"] = story_id
            item["timeline_id"] = timeline_id
            modules.append(item)
    _write(registry / "module-map.yaml", {"modules": modules})
    _write(root / "retrieval-tests.yaml", {"tests": []})
    if step_hook:
        step_hook("timeline_initialized")

    rows.append(
        {
            "story_id": story_id,
            "title": title,
            "status": "active",
            "primary_timeline": timeline_id,
            "current_volume": 0,
            "current_chapter": 0,
            "language": language,
            "storage_path": f"stories/{story_id}",
        }
    )
    if step_hook:
        step_hook("story_registry_updating")
    _write(catalog_path, catalog)
    if step_hook:
        step_hook("story_registered")
    return root
