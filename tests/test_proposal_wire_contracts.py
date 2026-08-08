from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from novel_rag.gui_middleware.errors import GuiMiddlewareError
from novel_rag.gui_middleware.wire_contracts import (
    KnowledgeKind,
    ProposalProviderConfigRequest,
    SplitKnowledgeProposalDocumentRequest,
    UpdateKnowledgeProposalRequest,
    UpdateOutlineProposalRequest,
    as_kwargs,
    parse_wire_contract,
    validate_proposal_document_ids,
)


ROOT = Path(__file__).resolve().parents[1]


def _scope() -> dict[str, str]:
    return {"kind": "story", "story_id": "story-a", "timeline_id": "main"}


def _outline_document(proposal_id: str = "outline-1") -> dict:
    return {
        "proposal_document_id": proposal_id,
        "title": "第一章",
        "level": "chapter",
        "outline_id": "chapter-1",
        "coordinate_intention": {"volume": 1, "chapter": 1},
        "content": {
            "summary": "开场",
            "nodes": [{"content": "角色抵达", "order": 1}],
        },
        "operation_intention": "replace",
        "version_intention": "auto_increment",
        "included": True,
    }


def _knowledge_document(proposal_id: str = "knowledge-1") -> dict:
    return {
        "proposal_document_id": proposal_id,
        "title": "角色资料",
        "knowledge_kind": "character_reference",
        "entity": "主角",
        "normalized_content": {"summary": "合成内容", "facts": [1, True]},
        "document_key_intention": "character-main",
        "version_intention": "new_version",
        "retrieval_queries": ["主角"],
        "included": True,
    }


def test_outline_update_request_is_strict_and_typed():
    request = parse_wire_contract(
        UpdateOutlineProposalRequest,
        {
            "command_id": "cmd-1",
            "target_scope": _scope(),
            "expected_snapshot_token": "snapshot-1",
            "documents": [_outline_document()],
        },
    )
    assert request.documents[0].level.value == "chapter"
    assert request.documents[0].content.nodes[0].content == "角色抵达"


def test_knowledge_update_request_is_strict_and_typed():
    request = parse_wire_contract(
        UpdateKnowledgeProposalRequest,
        {
            "command_id": "cmd-2",
            "target_scope": _scope(),
            "expected_snapshot_token": "snapshot-2",
            "documents": [_knowledge_document()],
        },
    )
    assert request.documents[0].knowledge_kind is KnowledgeKind.CHARACTER_REFERENCE
    assert request.documents[0].normalized_content == {"summary": "合成内容", "facts": [1, True]}
    assert as_kwargs(request)["documents"][0]["knowledge_kind"] == "character_reference"


def test_unknown_nested_field_is_rejected():
    value = _outline_document()
    value["content"]["nodes"][0]["server_owned"] = True
    with pytest.raises(GuiMiddlewareError, match="Unknown request fields"):
        parse_wire_contract(
            UpdateOutlineProposalRequest,
            {
                "command_id": "cmd-3",
                "target_scope": _scope(),
                "expected_snapshot_token": "snapshot-3",
                "documents": [value],
            },
        )


def test_read_only_fields_are_rejected_from_both_update_requests():
    outline = _outline_document()
    outline["source_upload_sha256"] = "a" * 64
    with pytest.raises(GuiMiddlewareError, match="Unknown request fields"):
        parse_wire_contract(
            UpdateOutlineProposalRequest,
            {
                "command_id": "cmd-4",
                "target_scope": _scope(),
                "expected_snapshot_token": "snapshot-4",
                "documents": [outline],
            },
        )

    knowledge = _knowledge_document()
    knowledge["metadata"] = {"status": "active"}
    with pytest.raises(GuiMiddlewareError, match="Unknown request fields"):
        parse_wire_contract(
            UpdateKnowledgeProposalRequest,
            {
                "command_id": "cmd-5",
                "target_scope": _scope(),
                "expected_snapshot_token": "snapshot-5",
                "documents": [knowledge],
            },
        )


def test_duplicate_ids_are_rejected_during_parse():
    with pytest.raises(GuiMiddlewareError, match="Duplicate proposal_document_id"):
        parse_wire_contract(
            UpdateOutlineProposalRequest,
            {
                "command_id": "cmd-6",
                "target_scope": _scope(),
                "expected_snapshot_token": "snapshot-6",
                "documents": [_outline_document(), _outline_document()],
            },
        )


def test_unknown_selector_helper_rejects_unknown_id():
    request = parse_wire_contract(
        UpdateKnowledgeProposalRequest,
        {
            "command_id": "cmd-7",
            "target_scope": _scope(),
            "expected_snapshot_token": "snapshot-7",
            "documents": [_knowledge_document()],
        },
    )
    with pytest.raises(GuiMiddlewareError, match="Unknown proposal_document_id"):
        validate_proposal_document_ids(request.documents, {"different-id"})

    with pytest.raises(GuiMiddlewareError, match="Missing proposal_document_id"):
        validate_proposal_document_ids(request.documents, {"knowledge-1", "knowledge-2"})


def test_snapshot_token_has_strict_string_shape():
    value = {
        "command_id": "cmd-8",
        "target_scope": _scope(),
        "expected_snapshot_token": 42,
        "documents": [_outline_document()],
    }
    with pytest.raises(GuiMiddlewareError, match="expected_snapshot_token"):
        parse_wire_contract(UpdateOutlineProposalRequest, value)


def test_knowledge_split_request_is_strict_and_positive():
    request = parse_wire_contract(
        SplitKnowledgeProposalDocumentRequest,
        {
            "command_id": "split-1",
            "target_scope": _scope(),
            "expected_snapshot_token": "snapshot-1",
            "proposal_document_id": "knowledge-1",
            "split_offset": 3,
        },
    )
    assert request.proposal_document_id == "knowledge-1"
    assert request.split_offset == 3

    with pytest.raises(GuiMiddlewareError, match="split_offset"):
        parse_wire_contract(
            SplitKnowledgeProposalDocumentRequest,
            {
                "command_id": "split-2",
                "target_scope": _scope(),
                "expected_snapshot_token": "snapshot-1",
                "proposal_document_id": "knowledge-1",
                "split_offset": 0,
            },
        )


def test_generated_contracts_exclude_free_proposal_and_internal_semantics():
    result = subprocess.run(
        [sys.executable, "scripts/generate_gui_contracts.py", "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    generated = (ROOT / "gui/src/services/generated/contracts.ts").read_text(encoding="utf-8")
    for forbidden in (
        "ProposalCommandRequest",
        "OutlineSemanticResult",
        "KnowledgeSemanticResult",
        "RawModelResponse",
    ):
        assert forbidden not in generated
    assert "UpdateOutlineProposalRequest" in generated
    assert "UpdateKnowledgeProposalRequest" in generated
    assert "SplitKnowledgeProposalDocumentRequest" in generated
    schema = json.loads((ROOT / "gui/src/services/generated/contracts.schema.json").read_text(encoding="utf-8"))
    assert "ProposalCommandRequest" not in schema["schemas"]

def test_proposal_provider_request_accepts_custom_base_url():
    request = parse_wire_contract(
        ProposalProviderConfigRequest,
        {
            "api_key": "secret",
            "model": "custom-model",
            "timeout_seconds": 30,
            "base_url": "https://gateway.example/v1",
        },
    )
    assert request.base_url == "https://gateway.example/v1"


def test_proposal_provider_request_rejects_unsafe_base_url():
    with pytest.raises(GuiMiddlewareError, match="base_url"):
        parse_wire_contract(
            ProposalProviderConfigRequest,
            {
                "api_key": "secret",
                "model": "custom-model",
                "timeout_seconds": 30,
                "base_url": "file:///etc/passwd",
            },
        )
    with pytest.raises(GuiMiddlewareError, match="base_url"):
        parse_wire_contract(
            ProposalProviderConfigRequest,
            {
                "api_key": "secret",
                "model": "custom-model",
                "timeout_seconds": 30,
                "base_url": "https://user:secret@example.com",
            },
        )


def test_proposal_provider_request_defaults_base_url_to_empty():
    request = parse_wire_contract(
        ProposalProviderConfigRequest,
        {"api_key": "secret", "model": "custom-model", "timeout_seconds": 30},
    )
    assert request.base_url == ""