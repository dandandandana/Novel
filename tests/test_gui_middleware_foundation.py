from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
import yaml

from novel_rag.gui_middleware.capabilities import project_capabilities
from novel_rag.gui_middleware.commands import GuiCommandGateway
from novel_rag.gui_middleware.contracts import CONTRACT_TYPES, export_json_schemas
from novel_rag.gui_middleware.diagnostics import DeveloperDiagnostics
from novel_rag.gui_middleware.errors import GuiMiddlewareError
from novel_rag.gui_middleware.events import EventBridge
from novel_rag.gui_middleware.presentation import production_effect
from novel_rag.gui_middleware.queries import GuiQueryService
from novel_rag.gui_middleware.scope_guard import ScopeGuard
from novel_rag.gui_middleware.snapshot import require_current_snapshot
from novel_rag.runtime import RuntimeState, RuntimeStore, new_runtime_task, runtime_snapshot
from novel_rag.runtime_service import RuntimeService


def _library(tmp_path: Path, *story_ids: str) -> Path:
    library = tmp_path / "library"
    (library / "registry").mkdir(parents=True)
    rows = []
    for story_id in story_ids or ("story-a",):
        rows.append({"story_id": story_id, "title": story_id, "primary_timeline": "main"})
        registry = library / "stories" / story_id / "registry"
        registry.mkdir(parents=True)
        (registry / "timelines.yaml").write_text(
            yaml.safe_dump({"timelines": [{"story_id": story_id, "timeline_id": "main", "name": "main"}]}),
            encoding="utf-8",
        )
    (library / "registry" / "stories.yaml").write_text(yaml.safe_dump({"stories": rows}), encoding="utf-8")
    return library


def _task(library: Path, task_id: str, *, story_id: str = "story-a", state: str = "PLANNING", volume: int = 1, chapter: int = 1, scene: int | None = None) -> dict:
    store = RuntimeStore(library)
    value = new_runtime_task({"story_id": story_id, "timeline_id": "main", "volume": volume, "chapter": chapter, "scene": scene, "task_id": task_id})
    value = store.create(value)
    task = value["runtime_task"]
    task["lifecycle"]["status"] = state
    task["lifecycle"]["current_stage"] = "planning" if state == "PLANNING" else None
    return store.commit({"runtime_task": task})["runtime_task"]


class FakeRuntimeService:
    def __init__(self, library: Path) -> None:
        self.store = RuntimeStore(library)
        self.calls = 0

    def list(self, *, story_id=None, status=None):
        return {"runtime_tasks": self.store.list_tasks(story_id=story_id, status=status)}

    def snapshot(self, task_id, *, story_id=None):
        return runtime_snapshot(self.store.load(task_id, story_id=story_id))

    def active_task(self, **coordinate):
        return self.store.resolve_active_task(**coordinate)

    def cancel(self, task_id, *, story_id=None):
        self.calls += 1
        return {"runtime_result": {"task_id": task_id, "status": "CANCELLED"}}


def test_contract_export_has_all_named_schemas_and_safe_unknown_policy():
    schemas = export_json_schemas()
    assert set(schemas) == {contract.contract_name for contract in CONTRACT_TYPES}
    assert all("schema_version" in schema["required"] for schema in schemas.values())
    assert all(schema["x-unknown-dangerous-action"] == "disabled" for schema in schemas.values())


def test_bookshelf_reads_registry_without_opening_story_databases(tmp_path, monkeypatch):
    library = _library(tmp_path, "story-a", "story-b")
    for story_id in ("story-a", "story-b"):
        db = library / "index" / "stories" / f"{story_id}.db"
        db.parent.mkdir(parents=True, exist_ok=True)
        db.write_bytes(b"must-not-open")
    service = FakeRuntimeService(library)
    opened: list[Path] = []
    original = Path.open

    def track(path, *args, **kwargs):
        if path.suffix == ".db":
            opened.append(path)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", track)
    view = GuiQueryService(library, service).list_books()
    assert [row["story_id"] for row in view["books"]] == ["story-a", "story-b"]
    assert opened == []


def test_scope_guard_rejects_story_timeline_task_and_artifact_mismatches(tmp_path):
    library = _library(tmp_path, "story-a", "story-b")
    _task(library, "task-a", story_id="story-a")
    guard = ScopeGuard(library)
    with pytest.raises(GuiMiddlewareError, match="世界线"):
        guard.timeline("story-a", "other")
    with pytest.raises(GuiMiddlewareError, match="任务"):
        guard.task("story-b", "main", "task-a")
    with pytest.raises(GuiMiddlewareError, match="Artifact"):
        guard.artifact("story-a", "main", "task-a", "missing")


def test_active_task_prefers_unique_nonhistorical_and_never_uses_timestamp(tmp_path):
    library = _library(tmp_path)
    _task(library, "old-failed", state="FAILED")
    _task(library, "new-active", state="PLANNING")
    store = RuntimeStore(library)
    resolved = store.resolve_active_task(story_id="story-a", timeline_id="main", volume=1, chapter=1)
    assert resolved["active_task"]["task_id"] == "new-active"
    _task(library, "second-active", state="STOP_BEFORE_REVISION")
    with pytest.raises(Exception) as caught:
        store.resolve_active_task(story_id="story-a", timeline_id="main", volume=1, chapter=1)
    assert getattr(caught.value, "code", None) == "ACTIVE_TASK_AMBIGUOUS"


def test_runtime_service_exposes_thin_snapshot_and_active_task_queries(tmp_path):
    library = _library(tmp_path)
    _task(library, "task-a")
    service = RuntimeService(library, lambda task_id, story_id: None)
    assert service.snapshot("task-a", story_id="story-a")["runtime_snapshot"]["task_id"] == "task-a"
    assert service.active_task(story_id="story-a", timeline_id="main", volume=1, chapter=1)["active_task"]["task_id"] == "task-a"


def test_chapter_directory_and_workspace_preserve_scene_scope(tmp_path):
    library = _library(tmp_path)
    _task(library, "scene-1", scene=1)
    _task(library, "scene-2", scene=2)
    queries = GuiQueryService(library, FakeRuntimeService(library))

    directory = queries.list_chapters("story-a", "main")
    assert directory["chapters"][0]["scenes"] == (1, 2)

    workspace = queries.get_chapter_workspace("story-a", "main", 1, 1, scene=2)
    assert workspace["chapter"] == {"volume": 1, "chapter": 1, "scene": 2}
    assert workspace["active_task_id"] == "scene-2"


def test_committed_canonical_history_is_exposed_to_directory_workspace_and_content(tmp_path):
    library = _library(tmp_path)
    volume_dir = library / "stories" / "story-a" / "history" / "volume-01"
    volume_dir.mkdir(parents=True)
    (volume_dir / "chapter-001.yaml").write_text(yaml.safe_dump({
        "metadata": {
            "document_id": "history-story-a-main-v01-c001",
            "story_id": "story-a",
            "timeline_id": "main",
            "document_type": "history",
            "title": "Volume 1 Chapter 1",
            "volume": 1,
            "chapter": 1,
            "scene": None,
            "version": "1.0",
            "status": "canon",
            "canonical_content_sha256": "e" * 64,
            "approval_id": "approval-test",
        },
        "content": "潮声越过旧码头。",
    }, allow_unicode=True), encoding="utf-8")
    queries = GuiQueryService(library, FakeRuntimeService(library))

    directory = queries.list_chapters("story-a", "main")
    chapter = next(row for row in directory["chapters"] if row["chapter"] == 1)
    assert chapter["canonical_status"] == "committed"

    workspace = queries.get_chapter_workspace("story-a", "main", 1, 1)
    assert workspace["canonical_status"] == "committed"
    assert workspace["canonical"]["content_ref"] == "history:story-a:history-story-a-main-v01-c001"
    assert workspace["canonical"]["content_sha256"] == "e" * 64

    content = queries.get_canonical_content("story-a", "main", 1, 1)
    assert content["content"] == "潮声越过旧码头。"
    assert content["document_id"] == "history-story-a-main-v01-c001"

    with pytest.raises(GuiMiddlewareError) as excinfo:
        queries.get_canonical_content("story-a", "main", 1, 99)
    assert excinfo.value.code == "CANONICAL_CONTENT_MISSING"


def test_outline_binding_stale_is_projected_as_author_recovery(tmp_path):
    library = _library(tmp_path)
    _task(library, "task-a", state="FAILED")
    store = RuntimeStore(library)
    value = store.load("task-a", story_id="story-a")
    value["runtime_task"]["last_error"] = {
        "runtime_error": {"details": {"pipeline_error_code": "OUTLINE_BINDING_STALE"}},
    }
    store.commit(value)

    snapshot = GuiQueryService(library, FakeRuntimeService(library)).get_task_snapshot("story-a", "main", "task-a")
    progress = snapshot["runtime_progress"]
    assert progress["reason_code"] == "OUTLINE_BINDING_STALE"
    assert progress["recovery"] == {
        "kind": "outline_binding_stale",
        "reason_code": "OUTLINE_BINDING_STALE",
        "message": "当前任务绑定的 Formal Outline 已失效。",
        "instruction": "请刷新 Formal Outline，确认最新内容后重新生成。",
        "target": "formal_outline",
        "can_retry": False,
    }


def test_snapshot_token_is_core_owned_and_changes_with_transaction_sequence(tmp_path):
    library = _library(tmp_path)
    _task(library, "task-a")
    store = RuntimeStore(library)
    first = runtime_snapshot(store.load("task-a", story_id="story-a"))["runtime_snapshot"]
    value = store.load("task-a", story_id="story-a")
    store.commit(value)
    second = runtime_snapshot(store.load("task-a", story_id="story-a"))["runtime_snapshot"]
    assert second["transaction_sequence"] > first["transaction_sequence"]
    assert second["snapshot_token"] != first["snapshot_token"]
    assert "middleware" not in json.dumps(second).lower()


def test_core_does_not_claim_unchanged_after_unverified_writeback_failure(tmp_path):
    library = _library(tmp_path)
    _task(library, "task-a", state="FAILED")
    store = RuntimeStore(library)
    value = store.load("task-a", story_id="story-a")
    value["runtime_task"]["lifecycle"]["current_stage"] = "writeback_commit"
    store.commit(value)
    snapshot = runtime_snapshot(store.load("task-a", story_id="story-a"))["runtime_snapshot"]
    assert snapshot["production_effect"]["status"] == "unknown"


def test_stale_snapshot_and_unknown_capability_fail_closed():
    with pytest.raises(GuiMiddlewareError) as caught:
        require_current_snapshot({"snapshot_token": "new"}, "old")
    assert caught.value.code == "SNAPSHOT_CONFLICT"
    action = project_capabilities([{"command": "future_force_write", "available": True}])[0]
    assert action["enabled"] is False
    assert action["danger"] == "unknown"


def test_command_id_deduplicates_and_reuse_conflicts(tmp_path):
    library = _library(tmp_path)
    _task(library, "task-a")
    runtime = FakeRuntimeService(library)
    gateway = GuiCommandGateway(library, runtime, receipt_root=tmp_path / "receipts")
    first = gateway.cancel_task(command_id="cmd-1", story_id="story-a", timeline_id="main", task_id="task-a")
    second = gateway.cancel_task(command_id="cmd-1", story_id="story-a", timeline_id="main", task_id="task-a")
    assert first["deduplicated"] is False
    assert second["deduplicated"] is True
    assert runtime.calls == 1
    with pytest.raises(GuiMiddlewareError) as caught:
        gateway._execute(command_id="cmd-1", command_type="other", request={"different": True}, dispatch=lambda: {}, reconcile=lambda _: {})
    assert caught.value.code == "COMMAND_ID_REUSE_CONFLICT"


def test_dispatched_receipt_is_reconciled_after_crash_without_redispatch(tmp_path):
    library = _library(tmp_path)
    runtime = FakeRuntimeService(library)
    gateway = GuiCommandGateway(library, runtime, receipt_root=tmp_path / "receipts")
    calls = {"dispatch": 0, "reconcile": 0}

    def crash_after_acceptance():
        calls["dispatch"] += 1
        raise SystemExit("crash window")

    request = {"story_id": "story-a", "timeline_id": "main", "task_id": "task-a"}
    with pytest.raises(SystemExit):
        gateway._execute(command_id="cmd-crash", command_type="resume_task", request=request, dispatch=crash_after_acceptance, reconcile=lambda _: {})

    def reconcile(_):
        calls["reconcile"] += 1
        return {"runtime_snapshot": {"task_id": "task-a"}}

    result = gateway._execute(command_id="cmd-crash", command_type="resume_task", request=request, dispatch=lambda: (_ for _ in ()).throw(AssertionError("redispatched")), reconcile=reconcile)
    assert result["command_receipt"]["reconciled"] is True
    assert calls == {"dispatch": 1, "reconcile": 1}


def test_events_are_notifications_and_gap_requires_snapshot():
    bridge = EventBridge()
    first = bridge.observe(None, {"task_id": "task-a", "identity": {"story_id": "story-a", "timeline_id": "main"}, "snapshot_token": "a"})
    second = bridge.observe({"task_id": "task-a", "snapshot_token": "a"}, {"task_id": "task-a", "identity": {"story_id": "story-a", "timeline_id": "main"}, "snapshot_token": "b"})
    assert first["event_source"] == "middleware_observer"
    assert bridge.client_action(last_sequence=1, event=second, known_event_ids=set()) == "accept_notification"
    assert bridge.client_action(last_sequence=0, event=second, known_event_ids=set()) == "refetch_snapshot"
    assert bridge.client_action(last_sequence=1, event=second, known_event_ids={second["event_id"]}) == "ignore_duplicate"


@pytest.mark.parametrize("status,allowed", [
    ("verified_unchanged", True), ("commit_verified", True), ("rollback_verified", True),
    ("pending_verification", False), ("unknown", False), ("future", False),
])
def test_production_effect_messages_are_evidence_based(status, allowed):
    view = production_effect({"status": status})
    claims_safe = "没有被" in view["message"] or "已保存并验证" in view["message"] or "已回滚并验证" in view["message"]
    assert claims_safe is allowed


def test_developer_mode_is_explicit_and_read_only(tmp_path):
    library = _library(tmp_path)
    _task(library, "task-a")
    with pytest.raises(GuiMiddlewareError) as caught:
        DeveloperDiagnostics(library, enabled=False).get_developer_snapshot("story-a", "main", "task-a")
    assert caught.value.code == "DEVELOPER_MODE_REQUIRED"
    diagnostics = DeveloperDiagnostics(library, enabled=True)
    snapshot = diagnostics.get_developer_snapshot("story-a", "main", "task-a")
    assert snapshot["task_id"] == "task-a"
    assert not any(hasattr(diagnostics, name) for name in ("force_transition", "skip_validator", "force_writeback", "set_runtime_state"))


def test_middleware_does_not_invent_writeback_confirmation_commands():
    public = {name for name in dir(GuiCommandGateway) if not name.startswith("_")}
    assert "prepare_writeback" not in public
    assert "commit_writeback" not in public
    assert "writeback_confirm" not in public
