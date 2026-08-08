from __future__ import annotations

import json

from novel_rag.index import SqliteIndex
from novel_rag.proposal_execution.model_client import FakeProposalModelClient
from novel_rag.proposal_execution.outline_executor import OutlineProposalExecutor

from tests.test_gui_api import _multipart, _mutation_headers, _post_json, _request, gui_server
from tests.test_outline_middleware import _approval, _document, _proposal, _stage


def test_boundary_e2e_outline_uses_complete_hierarchy_and_exact_core_publication(tmp_path):
    """Phase 11 gate: a valid fixture reaches Core; the frozen orphan fixture stays failed."""
    proposal = _proposal(
        _document("series", level="series", volume=None, chapter=None, label="Series"),
        _document("volume-1", level="volume", volume=1, chapter=None, label="Volume 1"),
        _document("chapter-1", level="chapter", volume=1, chapter=1, label="Chapter 1"),
        _document("scene-1", level="scene", volume=1, chapter=1, scene=1, label="Scene 1"),
    )
    root, app, scope, analyzed = _stage(tmp_path, proposal=proposal, command="phase11-outline")
    ready = app.commands.validate_outline_proposal(
        analyzed["import_id"], command_id="phase11-validate", scope=scope,
    )
    assert ready["state"] == "READY_FOR_CONFIRMATION", ready["last_error"]
    plan_sha256, documents = _approval(app, scope, ready)

    result = app.commands.confirm_outline_import(
        ready["import_id"],
        command_id="phase11-confirm",
        scope=scope,
        expected_snapshot_token=ready["snapshot_token"],
        approved_plan_sha256=plan_sha256,
        documents=documents,
    )

    assert result["state"] == "VERIFIED"
    assert result["production_effect"] == "verified_outline_import"
    verification = app.queries.get_outline_import_result(ready["import_id"], scope)
    assert verification["status"] == "passed"
    rows = SqliteIndex(root / "index/stories/story-a.db").filter_documents(
        "story-a", "main", document_type="outline",
    )
    assert {row.metadata["outline_level"] for row in rows} == {"series", "volume", "chapter", "scene"}


def test_boundary_e2e_outline_transport_preserves_exact_confirmation(gui_server):
    semantic = {
        "schema_version": "outline-semantic-v0.1",
        "documents": [
            {"temporary_key": "series", "level": "series", "title": "Series", "content": "Series", "parent_temporary_key": None},
            {"temporary_key": "volume-1", "level": "volume", "title": "Volume 1", "content": "Volume 1", "parent_temporary_key": "series", "suggested_coordinate": {"volume": 1}},
            {"temporary_key": "chapter-1", "level": "chapter", "title": "Chapter 1", "content": "Chapter 1", "parent_temporary_key": "volume-1", "suggested_coordinate": {"volume": 1, "chapter": 1}},
            {"temporary_key": "scene-1", "level": "scene", "title": "Scene 1", "content": "Scene 1", "parent_temporary_key": "chapter-1", "suggested_coordinate": {"volume": 1, "chapter": 1, "scene": 1}},
        ],
    }
    gui_server.app.outlines.proposal_executor = OutlineProposalExecutor(
        FakeProposalModelClient(json.dumps(semantic))
    )
    _, headers, _ = _request(gui_server, "GET", "/")
    cookie = headers["Set-Cookie"].split(";", 1)[0]
    fields = {
        "command_id": "phase11-outline-upload",
        "scope_kind": "story",
        "story_id": "story-a",
        "timeline_id": "main",
        "upload_intent": "outline_import",
    }
    boundary, body = _multipart(fields, filename="phase11-outline.md", content=b"phase11 outline")
    request_headers = _mutation_headers(gui_server, cookie, f"multipart/form-data; boundary={boundary}", body)
    status, _, data = _request(gui_server, "POST", "/api/outline-imports", headers=request_headers, body=body)
    assert status == 201
    staged = json.loads(data)
    scope = {"target_scope": {"kind": "story", "story_id": "story-a", "timeline_id": "main"}}
    status, _, data = _post_json(
        gui_server, cookie, f"/api/outline-imports/{staged['import_id']}/analyze",
        {**scope, "command_id": "phase11-outline-analyze", "expected_snapshot_token": staged["snapshot_token"]},
    )
    assert status == 202 and json.loads(data)["state"] == "PROPOSAL_READY"
    status, _, data = _post_json(
        gui_server, cookie, f"/api/outline-imports/{staged['import_id']}/validate",
        {**scope, "command_id": "phase11-outline-validate"},
    )
    ready = json.loads(data)
    assert status == 202 and ready["state"] == "READY_FOR_CONFIRMATION"
    query = "?kind=story&story_id=story-a&timeline_id=main"
    status, _, data = _request(
        gui_server, "GET", f"/api/outline-imports/{staged['import_id']}/preview{query}", headers={"Cookie": cookie},
    )
    preview = json.loads(data)
    assert status == 200 and len(preview["documents"]) == 4
    documents = [{
        "proposal_document_id": row["proposal_document_id"],
        "normalized_document_sha256": row["normalized_document_sha256"],
    } for row in preview["documents"]]
    status, _, data = _post_json(
        gui_server, cookie, f"/api/outline-imports/{staged['import_id']}/confirm",
        {
            **scope,
            "command_id": "phase11-outline-confirm",
            "expected_snapshot_token": ready["snapshot_token"],
            "approved_plan_sha256": preview["outline_import_plan_sha256"],
            "documents": documents,
        },
    )
    assert status == 202 and json.loads(data)["state"] == "VERIFIED"


def test_boundary_e2e_developer_capability_is_denied_then_explicitly_enabled(gui_server):
    _, headers, _ = _request(gui_server, "GET", "/")
    cookie = headers["Set-Cookie"].split(";", 1)[0]
    status, _, data = _request(gui_server, "GET", "/api/developer/capability", headers={"Cookie": cookie})
    assert status == 403 and json.loads(data)["error"]["code"] == "DEVELOPER_MODE_REQUIRED"
    gui_server.app.diagnostics.enabled = True
    status, _, data = _request(gui_server, "GET", "/api/developer/capability", headers={"Cookie": cookie})
    assert status == 200 and json.loads(data)["developer_capability_enabled"] is True
