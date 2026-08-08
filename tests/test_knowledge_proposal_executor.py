from __future__ import annotations

import json

import pytest

from novel_rag.knowledge.contracts import KnowledgeProposalRequest
from novel_rag.proposal_execution.contracts import ProposalExecutionContext, ProposalExecutionFailure, ProposalSource
from novel_rag.proposal_execution.knowledge_executor import (
    KnowledgeProposalExecutor,
    allowed_knowledge_kinds,
)
from novel_rag.proposal_execution.model_client import FakeProposalModelClient


def _source() -> ProposalSource:
    return ProposalSource(
        upload_id="upload-1",
        safe_filename="notes.md",
        original_filename_display="notes.md",
        media_type="text/markdown",
        size_bytes=1,
        upload_sha256="a" * 64,
        target_scope={"kind": "story", "story_id": "story-a", "timeline_id": "main"},
        upload_intent="knowledge_import",
        text="Synthetic source.",
    )


def _context(call_id: str = "call-1") -> ProposalExecutionContext:
    return ProposalExecutionContext(
        import_id="import-1",
        command_id="command-1",
        call_id=call_id,
        scope_kind="story",
        story_id="story-a",
        timeline_id="main",
        intent="knowledge_import",
        logical_model_profile="balanced",
    )


def _payload(kind: str = "character_reference") -> str:
    return json.dumps({
        "schema_version": "knowledge-semantic-v0.1",
        "documents": [{
            "temporary_key": "character-rin",
            "title": "Rin",
            "content": "A proposed character reference.",
            "knowledge_kind": kind,
            "entity": "character",
            "tags": ["character"],
            "suggested_dependencies": [],
            "semantic_conflict_advisory": None,
        }],
    })


def _request() -> KnowledgeProposalRequest:
    return KnowledgeProposalRequest(_context(), _source(), ("character_reference",))


def test_executor_adapts_raw_json_with_server_defaults_and_provenance() -> None:
    client = FakeProposalModelClient(_payload())
    result = KnowledgeProposalExecutor(client).execute(_request())
    row = result["documents"][0]
    assert row["included"] is True
    assert row["version_intention"] is None
    assert row["normalized_content"] == "A proposed character reference."
    assert row["proposed_document_type"] == "reference"
    assert row["provenance"]["source_upload_sha256"] == "a" * 64
    assert "version" not in row and "supersedes" not in row
    kind_schema = client.calls[0]["response_schema"]["properties"]["documents"]["items"]["properties"]["knowledge_kind"]
    assert kind_schema["enum"] == ["character_reference"]


def test_adapter_id_is_deterministic_and_source_is_not_mutated() -> None:
    source = _source()
    request = KnowledgeProposalRequest(_context(), source, ("character_reference",))
    first = KnowledgeProposalExecutor(FakeProposalModelClient(_payload())).execute(request)
    second = KnowledgeProposalExecutor(FakeProposalModelClient(_payload())).execute(request)
    assert first == second
    assert source.text == "Synthetic source."


def test_disallowed_kind_fails_before_model_call() -> None:
    client = FakeProposalModelClient(_payload())
    request = KnowledgeProposalRequest(_context(), _source(), ("character_state_proposal",))
    with pytest.raises(ProposalExecutionFailure) as caught:
        KnowledgeProposalExecutor(client).execute(request)
    assert caught.value.code == "KNOWLEDGE_ALLOWED_KINDS_INVALID"
    assert client.calls == []


def test_model_kind_is_checked_after_strict_parse() -> None:
    client = FakeProposalModelClient(_payload("world_reference"))
    with pytest.raises(ProposalExecutionFailure) as caught:
        KnowledgeProposalExecutor(client).execute(_request())
    assert caught.value.code == "KNOWLEDGE_KIND_NOT_ALLOWED"


def test_strict_parser_failure_is_not_repaired() -> None:
    client = FakeProposalModelClient('{"schema_version":"knowledge-semantic-v0.1","documents":[{"temporary_key":"x"}]}')
    with pytest.raises(ProposalExecutionFailure) as caught:
        KnowledgeProposalExecutor(client).execute(_request())
    assert caught.value.code == "SEMANTIC_SCHEMA_INVALID"


def test_scope_projection_uses_existing_publishability_authority() -> None:
    assert "character_reference" in allowed_knowledge_kinds("story")
    assert "character_state_proposal" not in allowed_knowledge_kinds("story")
    assert not allowed_knowledge_kinds("shared")
