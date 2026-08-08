import json
from pathlib import Path

import pytest

from novel_rag.proposal_execution import (
    ProposalExecutionContext,
    ProposalExecutionFailure,
    ProposalSource,
    ProviderProcessDiagnostics,
    parse_knowledge_semantic_result,
    parse_outline_semantic_result,
    validate_source_size,
)


@pytest.fixture(autouse=True)
def workspace_temp(monkeypatch):
    root = Path(r"D:\Novel\.test-tmp\proposal-contracts")
    root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("TMP", str(root))
    monkeypatch.setenv("TEMP", str(root))


def outline_payload(*, documents=None):
    return {
        "schema_version": "outline-semantic-v0.1",
        "documents": (
            [
            {
                "temporary_key": "series",
                "level": "series",
                "title": "Series",
                "content": "A proposed series.",
                "parent_temporary_key": None,
                "suggested_coordinate": None,
            },
            {
                "temporary_key": "volume-1",
                "level": "volume",
                "title": "Volume 1",
                "content": "A proposed volume.",
                "parent_temporary_key": "series",
                "suggested_coordinate": {"volume": 1},
            },
            ]
            if documents is None
            else documents
        ),
    }


def knowledge_payload(*, documents=None):
    return {
        "schema_version": "knowledge-semantic-v0.1",
        "documents": (
            [
            {
                "temporary_key": "character-rin",
                "title": "Rin",
                "content": "A proposed reference.",
                "knowledge_kind": "character_reference",
                "entity": "character",
                "tags": ["character"],
                "suggested_dependencies": [],
                "semantic_conflict_advisory": None,
            }
            ]
            if documents is None
            else documents
        ),
    }


def assert_schema_invalid(fn, value):
    with pytest.raises(ProposalExecutionFailure) as caught:
        fn(json.dumps(value, ensure_ascii=False))
    assert caught.value.code == "SEMANTIC_SCHEMA_INVALID"
    assert caught.value.retryable is False


def test_source_is_frozen_and_repr_safe():
    source = ProposalSource(
        upload_id="up-1",
        safe_filename="notes.txt",
        original_filename_display="notes.txt",
        media_type="text/plain",
        size_bytes=12,
        upload_sha256="a" * 64,
        target_scope={"kind": "story", "story_id": "story-a"},
        upload_intent="outline_import",
        text="PRIVATE_SOURCE_SENTINEL",
    )
    assert "PRIVATE_SOURCE_SENTINEL" not in repr(source)
    assert "text" not in source.safe_dict()
    with pytest.raises((AttributeError, TypeError)):
        source.upload_id = "other"  # type: ignore[misc]
    with pytest.raises(TypeError):
        source.target_scope["story_id"] = "other"  # type: ignore[index]


def test_context_keeps_all_distinct_identities_and_shared_scope():
    context = ProposalExecutionContext(
        import_id="import-1",
        command_id="command-1",
        call_id="call-1",
        scope_kind="shared",
        story_id=None,
        timeline_id=None,
        intent="knowledge_import",
        logical_model_profile="balanced",
    )
    assert context.import_id != context.command_id != context.call_id
    assert context.story_id is None and context.timeline_id is None


def test_failure_and_diagnostics_are_safe_and_single_protocol():
    diagnostics = ProviderProcessDiagnostics(
        provider="deepseek",
        logical_model_profile="deep",
        resolved_model="configured-model",
        call_id="call-1",
        timed_out=True,
        diagnostics_id="diag-1",
    )
    failure = ProposalExecutionFailure(
        "BACKEND_TIMEOUT",
        "The semantic backend timed out.",
        retryable=True,
        call_id="call-1",
        diagnostics=diagnostics,
        timed_out=True,
    )
    assert str(failure) == "The semantic backend timed out."
    assert failure.timeout is True
    assert failure.safe_dict()["diagnostics_id"] == "diag-1"
    assert "raw" not in diagnostics.safe_dict()


def test_source_size_uses_utf8_bytes_without_truncation():
    assert validate_source_size("汉", max_bytes=3) == 3
    with pytest.raises(ProposalExecutionFailure) as caught:
        validate_source_size("汉", max_bytes=2, call_id="call-1")
    assert caught.value.code == "SOURCE_TOO_LARGE"
    assert caught.value.call_id == "call-1"


def test_outline_valid_result_is_typed_and_parent_is_read_only():
    result = parse_outline_semantic_result(json.dumps(outline_payload()))
    assert result.documents[1].parent_temporary_key == "series"
    assert result.documents[1].suggested_coordinate["volume"] == 1
    with pytest.raises(TypeError):
        result.documents[1].suggested_coordinate["volume"] = 2  # type: ignore[index]


@pytest.mark.parametrize(
    "mutate",
    [
        lambda value: value.update(extra="x"),
        lambda value: value["documents"][0].update(extra="x"),
        lambda value: value["documents"][0].pop("title"),
        lambda value: value["documents"][0].update(level="not-a-level"),
        lambda value: value["documents"][0].update(title=7),
    ],
)
def test_outline_rejects_unknown_missing_enum_and_type(mutate):
    value = outline_payload()
    mutate(value)
    assert_schema_invalid(parse_outline_semantic_result, value)


def test_outline_rejects_duplicate_key_and_duplicate_temporary_key():
    duplicate_json = '{"secret-source-text":1,"secret-source-text":2}'
    with pytest.raises(ProposalExecutionFailure) as duplicate:
        parse_outline_semantic_result(duplicate_json)
    assert "secret-source-text" not in str(duplicate.value)
    assert duplicate.value.__cause__ is None
    assert duplicate.value.__suppress_context__ is True
    value = outline_payload(
        documents=[outline_payload()["documents"][0], outline_payload()["documents"][0].copy()]
    )
    assert_schema_invalid(parse_outline_semantic_result, value)


def test_outline_rejects_missing_parent_and_parent_cycle():
    missing_parent = outline_payload()
    missing_parent["documents"][1]["temporary_key"] = "secret-source-key"
    missing_parent["documents"][1]["parent_temporary_key"] = "missing"
    with pytest.raises(ProposalExecutionFailure) as error:
        parse_outline_semantic_result(json.dumps(missing_parent))
    assert "secret-source-key" not in str(error.value)
    cycle = outline_payload()
    cycle["documents"][0]["parent_temporary_key"] = "volume-1"
    assert_schema_invalid(parse_outline_semantic_result, cycle)


def test_outline_rejects_forbidden_server_authority_fields():
    value = outline_payload()
    value["documents"][0]["proposal_document_id"] = "server-owned"
    assert_schema_invalid(parse_outline_semantic_result, value)


def test_semantic_schema_versions_are_exact():
    outline = outline_payload()
    outline["schema_version"] = "future"
    assert_schema_invalid(parse_outline_semantic_result, outline)
    knowledge = knowledge_payload()
    knowledge["schema_version"] = "future"
    assert_schema_invalid(parse_knowledge_semantic_result, knowledge)


def test_knowledge_valid_result_and_kind_validation():
    result = parse_knowledge_semantic_result(json.dumps(knowledge_payload()))
    assert result.documents[0].knowledge_kind == "character_reference"
    invalid = knowledge_payload()
    invalid["documents"][0]["knowledge_kind"] = "not-allowed"
    assert_schema_invalid(parse_knowledge_semantic_result, invalid)


def test_knowledge_rejects_unknown_nested_and_forbidden_formal_fields():
    unknown = knowledge_payload()
    unknown["documents"][0]["nested"] = {"x": 1}
    assert_schema_invalid(parse_knowledge_semantic_result, unknown)
    forbidden = knowledge_payload()
    forbidden["documents"][0]["document_key_suggestion"] = "formal-key"
    assert_schema_invalid(parse_knowledge_semantic_result, forbidden)


@pytest.mark.parametrize(
    "raw",
    ["", "not-json", "[]", "null", "true", '{"schema_version":"v1"}'],
)
def test_both_parsers_reject_malformed_envelopes(raw):
    with pytest.raises(ProposalExecutionFailure) as outline_error:
        parse_outline_semantic_result(raw)
    with pytest.raises(ProposalExecutionFailure) as knowledge_error:
        parse_knowledge_semantic_result(raw)
    expected = "PROVIDER_EMPTY_RESPONSE" if raw == "" else (
        "PROVIDER_MALFORMED_JSON" if raw == "not-json" else "SEMANTIC_SCHEMA_INVALID"
    )
    assert outline_error.value.code == expected
    assert knowledge_error.value.code == expected
    if raw == "not-json":
        assert outline_error.value.__cause__ is None
        assert outline_error.value.__suppress_context__ is True


def test_document_count_limit_is_deterministic():
    value = outline_payload(documents=[])
    assert_schema_invalid(parse_outline_semantic_result, value)
    too_many = outline_payload(documents=[outline_payload()["documents"][0].copy() for _ in range(257)])
    assert_schema_invalid(parse_outline_semantic_result, too_many)
