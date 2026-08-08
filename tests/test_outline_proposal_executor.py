from __future__ import annotations

import json
from copy import deepcopy

import pytest

from novel_rag.proposal_execution.contracts import (
    ProposalExecutionContext,
    ProposalExecutionFailure,
    ProposalSource,
)
from novel_rag.proposal_execution.model_client import FakeProposalModelClient
from novel_rag.proposal_execution.outline_executor import (
    OUTLINE_SEMANTIC_SCHEMA,
    OutlineProposalExecutor,
)


def _source(text: str = "uploaded outline") -> ProposalSource:
    return ProposalSource(
        upload_id="up-outline-1",
        safe_filename="outline.txt",
        original_filename_display="outline.txt",
        media_type="text/plain",
        size_bytes=len(text.encode("utf-8")),
        upload_sha256="a" * 64,
        target_scope={"kind": "story", "story_id": "story-a", "timeline_id": "main"},
        upload_intent="outline_import",
        text=text,
    )


def _context(call_id: str = "call-1") -> ProposalExecutionContext:
    return ProposalExecutionContext(
        import_id="oi-1",
        command_id="cmd-1",
        call_id=call_id,
        scope_kind="story",
        story_id="story-a",
        timeline_id="main",
        intent="outline_import",
        logical_model_profile="balanced",
    )


def _semantic_payload(*, extra: dict | None = None) -> str:
    payload = {
        "schema_version": "outline-semantic-v0.1",
        "documents": [
            {
                "temporary_key": "chapter-1",
                "level": "chapter",
                "title": "Chapter 1",
                "content": "A deterministic outline summary.",
                "parent_temporary_key": None,
                "suggested_coordinate": {"volume": 1, "chapter": 1},
            }
        ],
    }
    if extra:
        payload.update(extra)
    return json.dumps(payload, ensure_ascii=False)


def test_executor_uses_fake_client_and_builds_editable_mapping_without_authority_fields():
    client = FakeProposalModelClient(_semantic_payload())
    proposal = OutlineProposalExecutor(client).execute(_source(), _context())

    assert proposal["schema_version"] == "outline-import-v0.1"
    assert proposal["import_id"] == "oi-1"
    assert proposal["source_upload_id"] == "up-outline-1"
    assert proposal["source_upload_sha256"] == "a" * 64
    row = proposal["documents"][0]
    assert row["included"] is True
    assert row["operation_intention"] == "add"
    assert row["version_intention"] == "auto_increment"
    assert row["coordinate_intention"] == {"volume": 1, "chapter": 1}
    assert row["content"] == {"summary": "A deterministic outline summary."}
    assert row["outline_id"] is None
    assert all(
        field not in row
        for field in (
            "document_id",
            "document_key",
            "version",
            "supersedes",
            "publication_decision",
        )
    )
    assert client.calls[0]["logical_profile"] == "balanced"
    assert "uploaded outline" in client.calls[0]["prompt"]
    assert "tools" not in client.calls[0]


def test_adapter_document_id_is_stable_and_uses_upload_and_temporary_key():
    client = FakeProposalModelClient(_semantic_payload())
    first = OutlineProposalExecutor(client).execute(_source(), _context())
    second = OutlineProposalExecutor(FakeProposalModelClient(_semantic_payload())).execute(
        _source(), _context("call-2")
    )
    first_id = first["documents"][0]["proposal_document_id"]
    assert first_id == second["documents"][0]["proposal_document_id"]
    assert first_id.startswith("outline-")
    assert "/" not in first_id and "\\" not in first_id and ".." not in first_id

    changed_key = json.loads(_semantic_payload())
    changed_key["documents"][0]["temporary_key"] = "chapter-2"
    changed = OutlineProposalExecutor(FakeProposalModelClient(json.dumps(changed_key))).execute(
        _source(), _context()
    )
    assert changed["documents"][0]["proposal_document_id"] != first_id


def test_strict_parse_failure_happens_before_adapter_and_does_not_repair():
    malformed = json.loads(_semantic_payload())
    malformed["documents"][0]["server_owned"] = "must fail"
    client = FakeProposalModelClient(json.dumps(malformed))
    executor = OutlineProposalExecutor(client)

    with pytest.raises(ProposalExecutionFailure) as caught:
        executor.execute(_source(), _context())
    assert caught.value.code == "SEMANTIC_SCHEMA_INVALID"
    assert caught.value.retryable is False
    assert len(client.calls) == 1
    assert "server_owned" not in client.calls[0]["response_schema"]


def test_source_size_rejection_happens_before_model_call():
    client = FakeProposalModelClient(_semantic_payload())
    executor = OutlineProposalExecutor(client, max_source_bytes=2)

    with pytest.raises(ProposalExecutionFailure) as caught:
        executor.execute(_source("too large"), _context())
    assert caught.value.code == "SOURCE_TOO_LARGE"
    assert client.calls == []


def test_semantic_schema_is_compact_and_has_no_server_owned_fields():
    schema = deepcopy(OUTLINE_SEMANTIC_SCHEMA)
    encoded = json.dumps(schema, ensure_ascii=False)
    for forbidden in (
        '"proposal_document_id"',
        '"document_id"',
        '"document_key"',
        '"included"',
        '"operation"',
        '"version"',
        '"supersedes"',
        '"production"',
    ):
        assert forbidden not in encoded

