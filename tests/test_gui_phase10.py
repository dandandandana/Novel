from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import yaml

from novel_rag.gui_middleware.diagnostics import DeveloperDiagnostics
from novel_rag.gui_middleware.errors import GuiMiddlewareError
from novel_rag.runtime import RuntimeStore, new_runtime_task


def _library(tmp_path: Path) -> Path:
    root = tmp_path / "library"
    (root / "registry").mkdir(parents=True)
    (root / "registry/stories.yaml").write_text(yaml.safe_dump({"stories": [{"story_id": "story-a"}]}), encoding="utf-8")
    registry = root / "stories/story-a/registry"
    registry.mkdir(parents=True)
    (registry / "timelines.yaml").write_text(yaml.safe_dump({"timelines": [{"story_id": "story-a", "timeline_id": "main"}, {"story_id": "story-a", "timeline_id": "branch"}]}), encoding="utf-8")
    store = RuntimeStore(root)
    value = store.create(new_runtime_task({"story_id": "story-a", "timeline_id": "main", "volume": 1, "chapter": 2, "task_id": "task-a"}))
    task = value["runtime_task"]
    task["lifecycle"]["status"] = "AWAITING_USER_APPROVAL"
    task["attempts"]["audit"] = 1
    store.commit({"runtime_task": task})
    return root


def _fingerprint(root: Path) -> list[tuple[str, str]]:
    return [(str(path.relative_to(root)), hashlib.sha256(path.read_bytes()).hexdigest()) for path in sorted(root.rglob("*")) if path.is_file()]


def test_developer_capability_is_server_authority_and_all_reads_are_denied_when_disabled(tmp_path):
    root = _library(tmp_path)
    diagnostics = DeveloperDiagnostics(root, enabled=False)
    for read in (
        diagnostics.get_capability,
        lambda: diagnostics.get_overview("story-a", "main"),
        lambda: diagnostics.get_module("story-a", "main", "task-a", "lifecycle"),
    ):
        with pytest.raises(GuiMiddlewareError) as caught:
            read()
        assert caught.value.code == "DEVELOPER_MODE_REQUIRED"


def test_overview_is_lightweight_scope_bound_and_declares_lazy_availability(tmp_path, monkeypatch):
    root = _library(tmp_path)
    diagnostics = DeveloperDiagnostics(root, enabled=True)
    monkeypatch.setattr(diagnostics, "get_raw_artifact", lambda *args: (_ for _ in ()).throw(AssertionError("heavy read")))
    overview = diagnostics.get_overview("story-a", "main")
    assert overview["developer_capability_enabled"] is True
    assert [row["task_id"] for row in overview["tasks"]] == ["task-a"]
    assert all(row["lazy"] is True for row in overview["modules"])
    unavailable = {row["module_id"] for row in overview["modules"] if not row["available"]}
    assert {"logs", "outline_import", "knowledge_import"} <= unavailable


def test_modules_are_explicit_read_only_projections_and_do_not_mutate_production(tmp_path):
    root = _library(tmp_path)
    diagnostics = DeveloperDiagnostics(root, enabled=True)
    before = _fingerprint(root)
    lifecycle = diagnostics.get_module("story-a", "main", "task-a", "lifecycle")
    attempts = diagnostics.get_module("story-a", "main", "task-a", "attempts")
    unavailable = diagnostics.get_module("story-a", "main", "task-a", "logs")
    after = _fingerprint(root)
    assert lifecycle["data"]["lifecycle"]["status"] == "AWAITING_USER_APPROVAL"
    assert attempts["data"]["attempts"]["audit"] == 1
    assert unavailable["available"] is False
    assert before == after
    assert not any(hasattr(diagnostics, name) for name in ("force_transition", "skip_validator", "force_approval", "force_index", "force_writeback"))


def test_developer_module_rejects_unknown_modules_and_cross_timeline_tasks(tmp_path):
    root = _library(tmp_path)
    diagnostics = DeveloperDiagnostics(root, enabled=True)
    with pytest.raises(GuiMiddlewareError) as unknown:
        diagnostics.get_module("story-a", "main", "task-a", "future_module")
    assert unknown.value.code == "DEVELOPER_MODULE_UNKNOWN"
    with pytest.raises(GuiMiddlewareError):
        diagnostics.get_module("story-a", "branch", "task-a", "lifecycle")
