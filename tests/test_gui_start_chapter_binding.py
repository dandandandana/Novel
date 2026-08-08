from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from novel_rag.gui_middleware.commands import GuiCommandGateway
from novel_rag.gui_middleware.errors import GuiMiddlewareError
from novel_rag.gui_middleware.wire_contracts import StartChapterRequest, parse_wire_contract


def _library(tmp_path: Path) -> Path:
    root = tmp_path / "library"
    (root / "registry").mkdir(parents=True)
    (root / "stories" / "story-a" / "registry").mkdir(parents=True)
    (root / "stories.yaml").write_text("", encoding="utf-8")
    (root / "registry" / "stories.yaml").write_text(
        yaml.safe_dump({"stories": [{"story_id": "story-a", "title": "Story A"}]}),
        encoding="utf-8",
    )
    (root / "stories" / "story-a" / "registry" / "timelines.yaml").write_text(
        yaml.safe_dump({"timelines": [{"story_id": "story-a", "timeline_id": "main"}]}),
        encoding="utf-8",
    )
    return root


def _document(level: str, document_id: str, coordinate: dict[str, int]) -> dict:
    return {
        "level": level,
        "document_id": document_id,
        "document_key": f"outline.{level}.{document_id}",
        "version": "1.0",
        "document_sha256": f"sha-{document_id}",
        "coordinate": coordinate,
    }


def _formal(*, token: str = "outline-v1") -> dict:
    series = _document("series", "series-1", {})
    volume = _document("volume", "volume-1", {"volume": 1})
    chapter = _document("chapter", "chapter-1", {"volume": 1, "chapter": 1})
    scene = _document("scene", "scene-2", {"volume": 1, "chapter": 1, "scene": 2})
    return {
        "outline_snapshot_token": token,
        "hierarchy": {
            "series": [series],
            "volumes": [{"document": volume, "chapters": [{"document": chapter, "scenes": [scene]}]}],
        },
    }


class _Runtime:
    def __init__(self) -> None:
        self.active_calls = 0
        self.starts: list[dict] = []

    def active_task(self, **_: object) -> dict:
        self.active_calls += 1
        return {"active_task": {}}

    def start(self, request: dict) -> dict:
        self.starts.append(request)
        return {"runtime_result": {"task_id": request["task_id"], "status": "started"}}

    def snapshot(self, task_id: str, *, story_id: str) -> dict:
        return {"runtime_snapshot": {"task_id": task_id, "story_id": story_id}}


def _gateway(tmp_path: Path, runtime: _Runtime, formal: dict, *, query_calls: list[tuple[str, str]] | None = None) -> GuiCommandGateway:
    library = _library(tmp_path)

    def query(story_id: str, timeline_id: str) -> dict:
        if query_calls is not None:
            query_calls.append((story_id, timeline_id))
        return formal

    return GuiCommandGateway(library, runtime, receipt_root=tmp_path / "receipts", formal_outline_query=query)


def _start(gateway: GuiCommandGateway, **overrides: object) -> dict:
    request = {
        "command_id": "cmd-start",
        "story_id": "story-a",
        "timeline_id": "main",
        "volume": 1,
        "chapter": 1,
        "expected_outline_snapshot_token": "outline-v1",
        "task_id": "task-1",
        "scene": 2,
    }
    request.update(overrides)
    return gateway.start_chapter(**request)


def test_start_requires_outline_token_at_wire_boundary():
    with pytest.raises(GuiMiddlewareError) as caught:
        parse_wire_contract(
            StartChapterRequest,
            {
                "command_id": "cmd",
                "story_id": "story-a",
                "timeline_id": "main",
                "volume": 1,
                "chapter": 1,
                "task_id": "task-1",
            },
        )
    assert caught.value.code == "INVALID_REQUEST"


def test_start_rejects_stale_outline_before_receipt_or_runtime(tmp_path):
    runtime = _Runtime()
    query_calls: list[tuple[str, str]] = []
    gateway = _gateway(tmp_path, runtime, _formal(token="outline-v2"), query_calls=query_calls)

    with pytest.raises(GuiMiddlewareError) as caught:
        _start(gateway)

    assert caught.value.code == "OUTLINE_FORMAL_STALE"
    assert runtime.starts == []
    assert query_calls == [("story-a", "main")]
    assert not (tmp_path / "receipts" / "cmd-start.yaml").exists()


def test_start_binds_server_outline_and_replay_skips_active_check(tmp_path):
    runtime = _Runtime()
    query_calls: list[tuple[str, str]] = []
    gateway = _gateway(tmp_path, runtime, _formal(), query_calls=query_calls)

    first = _start(gateway)
    second = _start(gateway)

    assert first["deduplicated"] is False
    assert second["deduplicated"] is True
    assert runtime.active_calls == 1
    assert len(runtime.starts) == 1
    assert query_calls == [("story-a", "main")]
    assert runtime.starts[0]["outline_binding"] == {
        "outline_snapshot_token": "outline-v1",
        "target": {"volume": 1, "chapter": 1, "scene": 2},
        "documents": [
            {
                "level": "series",
                "document_id": "series-1",
                "document_key": "outline.series.series-1",
                "version": "1.0",
                "document_sha256": "sha-series-1",
            },
            {
                "level": "volume",
                "document_id": "volume-1",
                "document_key": "outline.volume.volume-1",
                "version": "1.0",
                "document_sha256": "sha-volume-1",
            },
            {
                "level": "chapter",
                "document_id": "chapter-1",
                "document_key": "outline.chapter.chapter-1",
                "version": "1.0",
                "document_sha256": "sha-chapter-1",
            },
            {
                "level": "scene",
                "document_id": "scene-2",
                "document_key": "outline.scene.scene-2",
                "version": "1.0",
                "document_sha256": "sha-scene-2",
            },
        ],
    }


def test_start_active_task_is_checked_before_formal_query(tmp_path):
    runtime = _Runtime()
    query_calls: list[tuple[str, str]] = []
    gateway = _gateway(tmp_path, runtime, _formal(), query_calls=query_calls)
    runtime.active_task = lambda **_: {"active_task": {"task_id": "existing"}}  # type: ignore[method-assign]

    with pytest.raises(GuiMiddlewareError) as caught:
        _start(gateway)

    assert caught.value.code == "ACTIVE_TASK_EXISTS"
    assert query_calls == []
    assert runtime.starts == []
    assert not (tmp_path / "receipts" / "cmd-start.yaml").exists()


def test_start_rejects_conflicting_replay_and_browser_binding_fields(tmp_path):
    runtime = _Runtime()
    gateway = _gateway(tmp_path, runtime, _formal())
    _start(gateway)

    with pytest.raises(GuiMiddlewareError) as conflict:
        _start(gateway, task_id="task-2")
    assert conflict.value.code == "COMMAND_ID_REUSE_CONFLICT"
    assert len(runtime.starts) == 1

    with pytest.raises(GuiMiddlewareError) as injected:
        parse_wire_contract(
            StartChapterRequest,
            {
                "command_id": "cmd-injected",
                "story_id": "story-a",
                "timeline_id": "main",
                "volume": 1,
                "chapter": 1,
                "task_id": "task-injected",
                "expected_outline_snapshot_token": "outline-v1",
                "outline_binding": {"documents": []},
            },
        )
    assert injected.value.code == "INVALID_REQUEST"


def test_start_rejects_missing_target_and_incomplete_stack_before_receipt(tmp_path):
    runtime = _Runtime()
    missing = _gateway(tmp_path / "missing", runtime, _formal())
    with pytest.raises(GuiMiddlewareError) as target:
        _start(missing, chapter=99)
    assert target.value.code == "OUTLINE_TARGET_NOT_FOUND"

    formal = _formal()
    formal["hierarchy"]["series"] = []
    incomplete = _gateway(tmp_path / "incomplete", runtime, formal)
    with pytest.raises(GuiMiddlewareError) as stack:
        _start(incomplete)
    assert stack.value.code == "OUTLINE_STACK_INCOMPLETE"
    assert runtime.starts == []
