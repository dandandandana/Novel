from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from novel_rag.gui_middleware.application_service import GuiApplicationService
from novel_rag.gui_middleware.errors import GuiMiddlewareError
from novel_rag.gui_middleware.wire_contracts import (
    ApproveDraftRequest,
    SubmitAuthorEditRequest,
    as_kwargs,
    parse_wire_contract,
)


ROOT = Path(__file__).resolve().parents[1]


def test_transport_contract_bundle_has_typed_exact_approval_without_evidence_topology():
    schema = GuiApplicationService.schemas()["ApproveDraftRequest"]
    assert schema["required"] == [
        "command_id", "story_id", "timeline_id", "task_id", "snapshot_token", "draft_sha256",
    ]
    assert all(schema["properties"][name]["type"] == "string" for name in schema["required"])
    serialized = json.dumps(schema).lower()
    assert "audit_artifact" not in serialized
    assert "release_evidence" not in serialized
    assert "supporting_artifact" not in serialized


def test_author_edit_wire_contract_is_derived_and_strict():
    value = {
        "command_id": "edit-1",
        "story_id": "story-a",
        "timeline_id": "main",
        "task_id": "task-a",
        "expected_snapshot_token": "snapshot-a",
        "base_artifact_id": "artifact-a",
        "base_draft_sha256": "a" * 64,
        "edited_content": "edited",
    }
    assert as_kwargs(parse_wire_contract(SubmitAuthorEditRequest, value)) == value
    with pytest.raises(GuiMiddlewareError, match="Unknown request fields"):
        parse_wire_contract(SubmitAuthorEditRequest, {**value, "release_evidence_id": "forbidden"})


def test_approval_parser_rejects_missing_or_unknown_fields():
    value = {
        "command_id": "approve-1",
        "story_id": "story-a",
        "timeline_id": "main",
        "task_id": "task-a",
        "snapshot_token": "snapshot-a",
        "draft_sha256": "a" * 64,
    }
    assert isinstance(parse_wire_contract(ApproveDraftRequest, value), ApproveDraftRequest)
    with pytest.raises(GuiMiddlewareError, match="Missing required request field"):
        parse_wire_contract(ApproveDraftRequest, {key: item for key, item in value.items() if key != "draft_sha256"})


def test_generated_frontend_contracts_are_current():
    result = subprocess.run(
        [sys.executable, "scripts/generate_gui_contracts.py", "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr

