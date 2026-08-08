from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from novel_rag.gui_middleware.queries import GuiQueryService
from novel_rag.runtime import RuntimeOrchestratorError


def _library(tmp_path: Path) -> Path:
    library = tmp_path / "library"
    (library / "registry").mkdir(parents=True)
    (library / "stories" / "story-a" / "registry").mkdir(parents=True)
    (library / "registry" / "stories.yaml").write_text(
        yaml.safe_dump({"stories": [{"story_id": "story-a", "title": "Story A"}]}),
        encoding="utf-8",
    )
    (library / "stories" / "story-a" / "registry" / "timelines.yaml").write_text(
        yaml.safe_dump({"timelines": [{"story_id": "story-a", "timeline_id": "main"}]}),
        encoding="utf-8",
    )
    return library


def _document(level: str, *, volume: int | None = None, chapter: int | None = None, scene: int | None = None, document_id: str | None = None) -> dict[str, Any]:
    coordinate = {
        key: value
        for key, value in (("volume", volume), ("chapter", chapter), ("scene", scene))
        if value is not None
    }
    suffix = "-".join(str(value) for value in (volume, chapter, scene) if value is not None) or "series"
    return {
        "level": level,
        "document_id": document_id or f"{level}-{suffix}",
        "document_key": f"outline.{level}.{suffix}",
        "version": "1.0",
        "document_sha256": f"sha-{level}-{suffix}",
        "coordinate": coordinate,
        "title": f"{level} {suffix}",
    }


def _formal_view(*, include_volume: bool = True, include_series: bool = True, orphan: bool = False) -> dict[str, Any]:
    series = _document("series") if include_series else None
    volume = _document("volume", volume=2) if include_volume else None
    chapter = _document("chapter", volume=2, chapter=7)
    scene = _document("scene", volume=2, chapter=7, scene=3)
    chapter_branch = {"document": chapter, "scenes": [scene]}
    return {
        "schema_version": "formal-outline-read-v0.1",
        "outline_snapshot_token": "token-a",
        "hierarchy": {
            "series": [series] if series else [],
            "volumes": [{"document": volume, "chapters": [chapter_branch]}] if volume else [],
            "orphan_chapters": [chapter_branch] if orphan else [],
            "orphan_scenes": [],
        },
    }


class _Runtime:
    def __init__(self, tasks: list[dict[str, Any]] | None = None) -> None:
        self.tasks = tasks or []

    def list(self, *, story_id: str | None = None, status: str | None = None) -> dict[str, Any]:
        rows = [row for row in self.tasks if story_id is None or row.get("story_id") == story_id]
        return {"runtime_tasks": rows}

    def active_task(self, **coordinate: Any) -> dict[str, Any]:
        matching = [
            row for row in self.tasks
            if row.get("story_id") == coordinate.get("story_id")
            and all((row.get("coordinate", row).get(key) == value) for key, value in coordinate.items() if key != "story_id" and value is not None)
            and row.get("status") not in {"CANCELLED", "WRITEBACK_COMMITTED", "FAILED"}
        ]
        if len(matching) > 1:
            raise RuntimeOrchestratorError("ACTIVE_TASK_AMBIGUOUS", "ambiguous")
        row = matching[0] if matching else {}
        return {"active_task": {"task_id": row.get("task_id")}}

    def snapshot(self, task_id: str, *, story_id: str | None = None) -> dict[str, Any]:
        row = next(row for row in self.tasks if row.get("task_id") == task_id)
        return {"runtime_snapshot": {"state": row.get("status", "PLANNING")}}


def test_formal_outline_only_chapter_and_scene_are_projected(tmp_path: Path) -> None:
    library = _library(tmp_path)
    formal = _formal_view()
    queries = GuiQueryService(library, _Runtime(), formal_outline_query=lambda _story, _timeline: formal)

    view = queries.list_chapters("story-a", "main")

    assert [(row["volume"], row["chapter"]) for row in view["chapters"]] == [(2, 7)]
    row = view["chapters"][0]
    assert row["working_status"] == "outline_only"
    assert row["scenes"] == (3,)
    assert row["outline"]["status"] == "available"
    assert row["outline"]["outline_snapshot_token"] == "token-a"
    assert row["available_actions"][0]["command"] == "start_chapter"
    assert row["available_actions"][0]["enabled"] is True


def test_directory_is_deterministic_union_of_formal_history_and_runtime(tmp_path: Path) -> None:
    library = _library(tmp_path)
    history = library / "stories" / "story-a" / "history" / "volume-01" / "chapter-002"
    history.mkdir(parents=True)
    (history / "draft.yaml").write_text("draft: true\n", encoding="utf-8")
    runtime = _Runtime([
        {"story_id": "story-a", "coordinate": {"timeline_id": "main", "volume": 3, "chapter": 4, "scene": 2}, "task_id": "task-r", "status": "PLANNING"},
        {"story_id": "story-a", "coordinate": {"timeline_id": "main", "volume": 3, "chapter": 4, "scene": 2}, "task_id": "task-r-duplicate", "status": "FAILED"},
    ])
    queries = GuiQueryService(library, runtime, formal_outline_query=lambda _story, _timeline: _formal_view())

    view = queries.list_chapters("story-a", "main")

    assert [(row["volume"], row["chapter"]) for row in view["chapters"]] == [(1, 2), (2, 7), (3, 4)]
    assert view["chapters"][0]["working_status"] == "idle"
    assert view["chapters"][2]["scenes"] == (2,)


def test_orphan_formal_chapter_remains_visible_but_start_is_disabled(tmp_path: Path) -> None:
    library = _library(tmp_path)
    formal = _formal_view(include_volume=False, orphan=True)
    queries = GuiQueryService(library, _Runtime(), formal_outline_query=lambda _story, _timeline: formal)

    row = queries.list_chapters("story-a", "main")["chapters"][0]

    assert (row["volume"], row["chapter"]) == (2, 7)
    assert row["outline"]["status"] == "incomplete"
    action = row["available_actions"][0]
    assert action["enabled"] is False
    assert action["reason_code"] == "OUTLINE_STACK_INCOMPLETE"


def test_workspace_projects_exact_scene_documents_and_start_capability(tmp_path: Path) -> None:
    library = _library(tmp_path)
    formal = _formal_view()
    queries = GuiQueryService(library, _Runtime(), formal_outline_query=lambda _story, _timeline: formal)

    workspace = queries.get_chapter_workspace("story-a", "main", 2, 7, scene=3)

    assert workspace["chapter"] == {"volume": 2, "chapter": 7, "scene": 3}
    assert workspace["outline"]["status"] == "available"
    assert [row["level"] for row in workspace["outline"]["documents"]] == ["series", "volume", "chapter", "scene"]
    assert workspace["available_actions"][0]["command"] == "start_chapter"
    assert workspace["available_actions"][0]["enabled"] is True


def test_active_task_disables_server_projected_start_action(tmp_path: Path) -> None:
    library = _library(tmp_path)
    runtime = _Runtime([
        {"story_id": "story-a", "coordinate": {"timeline_id": "main", "volume": 2, "chapter": 7}, "task_id": "task-active", "status": "PLANNING"},
    ])
    queries = GuiQueryService(library, runtime, formal_outline_query=lambda _story, _timeline: _formal_view())

    row = queries.list_chapters("story-a", "main")["chapters"][0]

    action = row["available_actions"][0]
    assert row["active_task_id"] == "task-active"
    assert action["command"] == "start_chapter"
    assert action["enabled"] is False
    assert action["reason_code"] == "ACTIVE_TASK_EXISTS"
