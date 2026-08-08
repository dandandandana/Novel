from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from novel_rag.outline_middleware import OutlineApplicationService, OutlineScope
from novel_rag.outline_middleware.contracts import OutlineMiddlewareError
from novel_rag.proposal_execution.contracts import ProposalExecutionFailure
from novel_rag.scaffold import create_story


SCOPE = OutlineScope("story", "story-a", "main")


class RecordingExecutor:
    def __init__(self, *, fail: Exception | None = None) -> None:
        self.calls: list[tuple[object, object]] = []
        self.fail = fail

    def execute(self, source, context):
        self.calls.append((source, context))
        if self.fail is not None:
            raise self.fail
        return {
            "schema_version": "outline-import-v0.1",
            "import_id": context.import_id,
            "source_upload_id": source.upload_id,
            "source_upload_sha256": source.upload_sha256,
            "documents": [{
                "proposal_document_id": "generated-1",
                "title": "Generated",
                "level": "chapter",
                "content": {"summary": "Generated"},
                "coordinate_intention": {"volume": 1, "chapter": 1},
                "operation_intention": "add",
                "included": True,
            }],
        }


def _library(tmp_path: Path, executor: object) -> tuple[OutlineApplicationService, dict]:
    for relative, value in (
        ("registry/layout.yaml", {"layout_version": "2.0"}),
        ("registry/stories.yaml", {"stories": []}),
        ("shared/registry/module-defaults.yaml", {"modules": []}),
        ("shared/registry/version-map.yaml", {"versions": []}),
    ):
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(value), encoding="utf-8")
    create_story(tmp_path, story_id="story-a", title="Story A")
    service = OutlineApplicationService(tmp_path, tmp_path / "index", proposal_executor=executor)
    snapshot = service.create_outline_upload(
        command_id="upload-1",
        target_scope=SCOPE.as_dict(),
        original_filename="outline.md",
        media_type="text/markdown",
        content=b"SOURCE_SENTINEL",
    )
    return service, snapshot


def test_executor_is_constructed_from_receipt_source_and_context(tmp_path: Path) -> None:
    executor = RecordingExecutor()
    service, snapshot = _library(tmp_path, executor)

    result = service.analyze_outline_import(snapshot["import_id"], command_id="analyze-1", scope=SCOPE)

    assert result["state"] == "PROPOSAL_READY"
    assert len(executor.calls) == 1
    source, context = executor.calls[0]
    assert source.safe_dict()["upload_sha256"] == snapshot["source_upload_sha256"]
    assert "text" not in source.safe_dict()
    assert context.import_id == snapshot["import_id"]
    assert context.command_id == "analyze-1"
    assert context.call_id.startswith("call-")


def test_duplicate_analyze_command_does_not_call_executor_twice(tmp_path: Path) -> None:
    executor = RecordingExecutor()
    service, snapshot = _library(tmp_path, executor)

    first = service.analyze_outline_import(snapshot["import_id"], command_id="analyze-1", scope=SCOPE)
    second = service.analyze_outline_import(snapshot["import_id"], command_id="analyze-1", scope=SCOPE)

    assert second == first
    assert len(executor.calls) == 1


def test_analysis_claim_rejects_stale_snapshot(tmp_path: Path) -> None:
    executor = RecordingExecutor()
    service, snapshot = _library(tmp_path, executor)
    with pytest.raises(OutlineMiddlewareError) as failure:
        service.analyze_outline_import(
            snapshot["import_id"], command_id="analyze-1", scope=SCOPE,
            expected_snapshot_token="stale",
        )
    assert getattr(failure.value, "code", None) == "OUTLINE_SNAPSHOT_STALE"
    assert executor.calls == []


def test_structured_analysis_failure_can_retry(tmp_path: Path) -> None:
    executor = RecordingExecutor(
        fail=ProposalExecutionFailure(
            "PROVIDER_TIMEOUT",
            "Provider request timed out.",
            retryable=True,
            timed_out=True,
        )
    )
    service, snapshot = _library(tmp_path, executor)

    failed = service.analyze_outline_import(snapshot["import_id"], command_id="analyze-1", scope=SCOPE)
    assert failed["state"] == "ANALYSIS_FAILED"
    assert failed["last_error"]["code"] == "PROVIDER_TIMEOUT"
    assert "retry_analysis" in failed["capabilities"]
    assert "SOURCE_SENTINEL" not in (tmp_path / "stories/story-a/runtime/outline-imports" / snapshot["import_id"] / "snapshot.yaml").read_text(encoding="utf-8")

    service.proposal_executor = RecordingExecutor()
    retried = service.retry_analysis(snapshot["import_id"], command_id="retry-1", scope=SCOPE)
    assert retried["state"] == "PROPOSAL_READY"


def test_executor_root_identity_is_not_repaired(tmp_path: Path) -> None:
    class WrongIdentityExecutor(RecordingExecutor):
        def execute(self, source, context):
            result = super().execute(source, context)
            result["import_id"] = "oi-other"
            return result

    service, snapshot = _library(tmp_path, WrongIdentityExecutor())
    failed = service.analyze_outline_import(snapshot["import_id"], command_id="analyze-1", scope=SCOPE)

    assert failed["state"] == "ANALYSIS_FAILED"
    assert failed["last_error"]["code"] == "OUTLINE_PROPOSAL_IDENTITY_INVALID"


def test_cancel_while_provider_runs_rejects_late_result(tmp_path: Path) -> None:
    entered = threading.Event()
    release = threading.Event()

    class BlockingExecutor(RecordingExecutor):
        def execute(self, source, context):
            entered.set()
            assert release.wait(timeout=3)
            return super().execute(source, context)

    executor = BlockingExecutor()
    service, snapshot = _library(tmp_path, executor)
    results: list[dict] = []
    worker = threading.Thread(
        target=lambda: results.append(
            service.analyze_outline_import(snapshot["import_id"], command_id="analyze-1", scope=SCOPE)
        )
    )
    worker.start()
    assert entered.wait(timeout=3)

    cancelled = service.cancel_outline_import(snapshot["import_id"], command_id="cancel-1", scope=SCOPE)
    assert cancelled["state"] == "CANCELLED"
    release.set()
    worker.join(timeout=3)

    assert not worker.is_alive()
    assert results[0]["state"] == "CANCELLED"
    assert service.get_outline_import_snapshot(snapshot["import_id"], SCOPE)["state"] == "CANCELLED"


def test_deadline_grace_recovery_rejects_late_result(tmp_path: Path) -> None:
    now = [datetime(2026, 1, 1, tzinfo=timezone.utc)]
    entered = threading.Event()
    release = threading.Event()

    class BlockingExecutor(RecordingExecutor):
        def execute(self, source, context):
            entered.set()
            assert release.wait(timeout=3)
            return super().execute(source, context)

    executor = BlockingExecutor()
    service, snapshot = _library(tmp_path, executor)
    service._clock = lambda: now[0]
    service.analysis_timeout_seconds = 10
    service.analysis_grace_seconds = 1
    results: list[dict] = []
    worker = threading.Thread(
        target=lambda: results.append(
            service.analyze_outline_import(snapshot["import_id"], command_id="analyze-1", scope=SCOPE)
        )
    )
    worker.start()
    assert entered.wait(timeout=3)

    now[0] += timedelta(seconds=12)
    recovered = service.get_outline_import_snapshot(snapshot["import_id"], SCOPE)
    assert recovered["state"] == "ANALYSIS_FAILED"
    assert recovered["last_error"]["code"] == "ANALYSIS_INTERRUPTED"
    release.set()
    worker.join(timeout=3)

    assert not worker.is_alive()
    assert results[0]["state"] == "ANALYSIS_FAILED"
