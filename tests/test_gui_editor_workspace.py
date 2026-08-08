from __future__ import annotations

from pathlib import Path

import pytest

from novel_rag.gui_middleware.editor_workspace import EditorWorkspaceApplicationService, EditorWorkspaceDraftStore
from novel_rag.gui_middleware.errors import GuiMiddlewareError


class _Queries:
    def __init__(self) -> None:
        self.artifact_id = "draft-a"
        self.sha256 = "a" * 64

    def get_task_snapshot(self, story_id: str, timeline_id: str, task_id: str):
        return {
            "story_id": story_id,
            "timeline_id": timeline_id,
            "task_id": task_id,
            "snapshot_token": "snapshot-a",
            "active_draft": {"artifact_id": self.artifact_id, "sha256": self.sha256},
        }


class _Commands:
    def __init__(self) -> None:
        self.requests: list[dict[str, object]] = []

    def submit_author_edit(self, **request):
        self.requests.append(dict(request))
        return {"command_receipt": {"command_id": request["command_id"], "dispatch_state": "resolved"}, "deduplicated": False}


def _service(tmp_path: Path):
    queries = _Queries()
    commands = _Commands()
    return EditorWorkspaceApplicationService(EditorWorkspaceDraftStore(tmp_path / "workspaces"), queries, commands), queries, commands


def _save(service: EditorWorkspaceApplicationService, *, revision: int, content: str):
    return service.save(
        "story-a",
        "main",
        "task-a",
        expected_workspace_revision=revision,
        base_artifact_id="draft-a",
        base_sha256="a" * 64,
        editor_content=content,
    )["workspace"]


def test_autosave_uses_revision_cas_and_never_last_write_wins(tmp_path: Path):
    service, _, _ = _service(tmp_path)
    first = _save(service, revision=0, content="window A revision 1")
    second = _save(service, revision=first["workspace_revision"], content="window A revision 2")

    with pytest.raises(GuiMiddlewareError) as conflict:
        _save(service, revision=first["workspace_revision"], content="stale window B")

    assert conflict.value.code == "WORKSPACE_REVISION_CONFLICT"
    assert service.get("story-a", "main", "task-a")["workspace"]["editor_content"] == second["editor_content"]


def test_runtime_draft_change_marks_workspace_stale_and_blocks_submit(tmp_path: Path):
    service, queries, commands = _service(tmp_path)
    _save(service, revision=0, content="recoverable author text")
    queries.artifact_id = "draft-b"
    queries.sha256 = "b" * 64

    assert service.get("story-a", "main", "task-a")["workspace"]["stale_base"] is True
    with pytest.raises(GuiMiddlewareError) as stale:
        service.submit(
            command_id="submit-1",
            story_id="story-a",
            timeline_id="main",
            task_id="task-a",
            expected_snapshot_token="snapshot-b",
            base_artifact_id="draft-a",
            base_draft_sha256="a" * 64,
            edited_content="recoverable author text",
        )
    assert stale.value.code == "WORKSPACE_BASE_STALE"
    assert commands.requests == []


def test_explicit_submit_requires_exact_saved_content_and_retains_receipt(tmp_path: Path):
    service, _, commands = _service(tmp_path)
    _save(service, revision=0, content="exact saved author text")
    request = {
        "command_id": "submit-1",
        "story_id": "story-a",
        "timeline_id": "main",
        "task_id": "task-a",
        "expected_snapshot_token": "snapshot-a",
        "base_artifact_id": "draft-a",
        "base_draft_sha256": "a" * 64,
        "edited_content": "exact saved author text",
    }
    receipt = service.submit(**request)
    workspace = service.get("story-a", "main", "task-a")["workspace"]

    assert commands.requests == [request]
    assert receipt["command_receipt"]["command_id"] == "submit-1"
    assert workspace["submitted"] is True
    assert workspace["editor_content"] == "exact saved author text"
    assert workspace["runtime_artifact"] is False
    assert workspace["audited"] is False
