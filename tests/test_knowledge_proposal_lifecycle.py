from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from novel_rag.knowledge import KnowledgeScope, KnowledgeService
from novel_rag.knowledge.errors import KnowledgeError
from novel_rag.knowledge.contracts import KnowledgeProposalRequest
from novel_rag.proposal_execution.contracts import (
    ProposalExecutionContext,
    ProposalExecutionFailure,
    ProposalSource,
)
from novel_rag.proposal_execution.knowledge_executor import KnowledgeProposalExecutor
from novel_rag.proposal_execution.model_client import FakeProposalModelClient
from novel_rag.scaffold import create_story


PAYLOAD = json.dumps({
    "schema_version": "knowledge-semantic-v0.1",
    "documents": [{
        "temporary_key": "rin",
        "title": "Rin",
        "content": "Generated reference.",
        "knowledge_kind": "character_reference",
        "entity": "character",
        "tags": [],
        "suggested_dependencies": [],
        "semantic_conflict_advisory": None,
    }],
})


def _library(tmp_path: Path) -> tuple[KnowledgeService, KnowledgeScope, dict]:
    (tmp_path / "registry").mkdir(parents=True)
    (tmp_path / "shared/registry").mkdir(parents=True)
    (tmp_path / "registry/layout.yaml").write_text("layout_version: '2.0'", encoding="utf-8")
    (tmp_path / "registry/stories.yaml").write_text("stories: []", encoding="utf-8")
    (tmp_path / "shared/registry/module-defaults.yaml").write_text("modules: []", encoding="utf-8")
    (tmp_path / "shared/registry/version-map.yaml").write_text("versions: []", encoding="utf-8")
    create_story(tmp_path, story_id="story-a", title="Story A")
    client = FakeProposalModelClient(PAYLOAD)
    service = KnowledgeService(
        tmp_path,
        tmp_path / "index",
        proposal_executor=KnowledgeProposalExecutor(client),
    )
    snapshot = service.create_upload(
        command_id="upload-1",
        scope_kind="story",
        story_id="story-a",
        timeline_id="main",
        filename="source.md",
        media_type="text/markdown",
        content=b"SOURCE_SENTINEL",
    )
    return service, KnowledgeScope("story", "story-a", "main"), snapshot


def test_formal_executor_is_constructed_from_immutable_source_request(tmp_path: Path) -> None:
    service, scope, snapshot = _library(tmp_path)
    captured: list[object] = []

    class RecordingExecutor:
        def execute(self, request):
            captured.append(request)
            return KnowledgeProposalExecutor(FakeProposalModelClient(PAYLOAD)).execute(request)

    service.proposal_executor = RecordingExecutor()
    result = service.analyze_import(snapshot["import_id"], command_id="analyze-1", scope=scope)
    assert result["state"] == "PROPOSAL_READY"
    request = captured[0]
    assert isinstance(request, KnowledgeProposalRequest)
    assert isinstance(request.context, ProposalExecutionContext)
    assert isinstance(request.source, ProposalSource)
    assert request.source.safe_dict()["upload_sha256"] == snapshot["source_upload_sha256"]
    assert "text" not in request.source.safe_dict()
    assert request.context.command_id == "analyze-1"


def test_duplicate_command_does_not_invoke_model_twice(tmp_path: Path) -> None:
    service, scope, snapshot = _library(tmp_path)
    client = FakeProposalModelClient(PAYLOAD)
    service.proposal_executor = KnowledgeProposalExecutor(client)
    first = service.analyze_import(snapshot["import_id"], command_id="analyze-1", scope=scope)
    second = service.analyze_import(snapshot["import_id"], command_id="analyze-1", scope=scope)
    assert second == first
    assert len(client.calls) == 1


def test_analysis_claim_rejects_stale_snapshot(tmp_path: Path) -> None:
    service, scope, snapshot = _library(tmp_path)
    with pytest.raises(KnowledgeError) as failure:
        service.analyze_import(
            snapshot["import_id"], command_id="analyze-1", scope=scope,
            expected_snapshot_token="stale",
        )
    assert failure.value.code == "KNOWLEDGE_SNAPSHOT_STALE"


def test_analysis_failure_is_structured_and_retryable_without_source_text(tmp_path: Path) -> None:
    service, scope, snapshot = _library(tmp_path)

    class FailingExecutor:
        def execute(self, request):
            raise ProposalExecutionFailure(
                "PROVIDER_TIMEOUT",
                "Provider request timed out.",
                retryable=True,
                call_id=request.context.call_id,
                timed_out=True,
            )

    service.proposal_executor = FailingExecutor()
    failed = service.analyze_import(snapshot["import_id"], command_id="analyze-1", scope=scope)
    assert failed["state"] == "ANALYSIS_FAILED"
    assert failed["last_error"]["code"] == "PROVIDER_TIMEOUT"
    assert "retry_analysis" in failed["capabilities"]
    root = tmp_path / "stories/story-a/runtime/knowledge-imports" / snapshot["import_id"]
    for path in (root / "snapshot.yaml", root / "attempts", root / "command-receipts"):
        paths = [path] if path.is_file() else list(path.glob("*.yaml"))
        assert all("SOURCE_SENTINEL" not in item.read_text(encoding="utf-8") for item in paths)

    service.proposal_executor = KnowledgeProposalExecutor(FakeProposalModelClient(PAYLOAD))
    retried = service.retry_analysis(snapshot["import_id"], command_id="retry-1", scope=scope)
    assert retried["state"] == "PROPOSAL_READY"


def test_cancel_while_provider_runs_rejects_late_result(tmp_path: Path) -> None:
    service, scope, snapshot = _library(tmp_path)
    entered = threading.Event()
    release = threading.Event()

    class BlockingExecutor:
        def execute(self, request):
            entered.set()
            assert release.wait(timeout=3)
            return KnowledgeProposalExecutor(FakeProposalModelClient(PAYLOAD)).execute(request)

    service.proposal_executor = BlockingExecutor()
    result: list[dict] = []
    worker = threading.Thread(
        target=lambda: result.append(service.analyze_import(snapshot["import_id"], command_id="analyze-1", scope=scope)),
    )
    worker.start()
    assert entered.wait(timeout=3)
    cancelled = service.cancel_import(snapshot["import_id"], command_id="cancel-1", scope=scope)
    assert cancelled["state"] == "CANCELLED"
    release.set()
    worker.join(timeout=3)
    assert not worker.is_alive()
    assert result[0]["state"] == "CANCELLED"
    assert service.get_import_snapshot(snapshot["import_id"], scope=scope)["state"] == "CANCELLED"


def test_deadline_grace_recovers_analyzing_and_rejects_late_result(tmp_path: Path) -> None:
    now = [datetime(2026, 1, 1, tzinfo=timezone.utc)]
    service, scope, snapshot = _library(tmp_path)
    service._clock = lambda: now[0]
    service.analysis_timeout_seconds = 10
    service.analysis_grace_seconds = 1
    entered = threading.Event()
    release = threading.Event()

    class BlockingExecutor:
        def execute(self, request):
            entered.set()
            assert release.wait(timeout=3)
            return KnowledgeProposalExecutor(FakeProposalModelClient(PAYLOAD)).execute(request)

    service.proposal_executor = BlockingExecutor()
    result: list[dict] = []
    worker = threading.Thread(
        target=lambda: result.append(service.analyze_import(snapshot["import_id"], command_id="analyze-1", scope=scope)),
    )
    worker.start()
    assert entered.wait(timeout=3)
    now[0] += timedelta(seconds=12)
    recovered = service.get_import_snapshot(snapshot["import_id"], scope=scope)
    assert recovered["state"] == "ANALYSIS_FAILED"
    assert recovered["last_error"]["code"] == "ANALYSIS_INTERRUPTED"
    release.set()
    worker.join(timeout=3)
    assert not worker.is_alive()
    assert result[0]["state"] == "ANALYSIS_FAILED"
