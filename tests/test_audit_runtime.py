from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import yaml

from novel_rag.audit import AuditPipelineError, run_audit_pipeline, validate_audit_runtime
from novel_rag.index import SqliteIndex
from novel_rag.layout import AUDIT_ARTIFACT_FILES, shared_index_path, story_index_path
from novel_rag.planning import snapshot_persistent_state

from .audit_support import DeterministicAuditExecutor, prepare_audit_runtime


def test_runtime_atomic_write_stops_before_revision_and_preserves_draft(tmp_path):
    index_root = prepare_audit_runtime(tmp_path)
    story = "outline-pipeline-fixture"
    runtime = tmp_path / "stories" / story / "runtime/current-task"
    rendered = runtime / "rendered-draft.md"
    before_draft = hashlib.sha256(rendered.read_bytes()).hexdigest()
    before = snapshot_persistent_state(tmp_path, index_root, story)
    result = run_audit_pipeline(tmp_path, index_root, story_id=story, executor=DeterministicAuditExecutor("good"), write_runtime=True)
    assert all((runtime / filename).is_file() for filename in AUDIT_ARTIFACT_FILES)
    assert hashlib.sha256(rendered.read_bytes()).hexdigest() == before_draft
    assert snapshot_persistent_state(tmp_path, index_root, story).digest == before.digest
    assert result["audit_result"]["audit_stage"]["stop_reason"] == "STOP_BEFORE_REVISION"
    assert result["audit_result"]["audit_stage"]["revision_executed"] is False
    assert validate_audit_runtime(tmp_path, index_root, story_id=story)["audit_runtime_validation"]["status"] == "passed"


def test_valid_failure_report_and_plan_are_retained_without_success_status(tmp_path):
    index_root = prepare_audit_runtime(tmp_path)
    story = "outline-pipeline-fixture"
    result = run_audit_pipeline(tmp_path, index_root, story_id=story, executor=DeterministicAuditExecutor("ruler_violation"), write_runtime=True)
    stage = result["audit_result"]["audit_stage"]
    assert stage["status"] == "release_blocked"
    assert stage["release_allowed"] is False
    runtime = tmp_path / "stories" / story / "runtime/current-task"
    assert (runtime / "audit-report.yaml").exists()
    assert (runtime / "revision-plan.yaml").exists()


def test_invalid_report_creates_no_audit_runtime(tmp_path):
    index_root = prepare_audit_runtime(tmp_path)
    story = "outline-pipeline-fixture"
    runtime = tmp_path / "stories" / story / "runtime/current-task"
    with pytest.raises(AuditPipelineError):
        run_audit_pipeline(tmp_path, index_root, story_id=story, executor=DeterministicAuditExecutor("malformed"), write_runtime=True)
    assert not any((runtime / filename).exists() for filename in AUDIT_ARTIFACT_FILES)


def test_repeated_run_has_unique_audit_run_id(tmp_path):
    index_root = prepare_audit_runtime(tmp_path)
    story = "outline-pipeline-fixture"
    first = run_audit_pipeline(tmp_path, index_root, story_id=story, executor=DeterministicAuditExecutor(), write_runtime=True)
    second = run_audit_pipeline(tmp_path, index_root, story_id=story, executor=DeterministicAuditExecutor(), write_runtime=True)
    assert first["audit_result"]["audit_stage"]["audit_run_id"] != second["audit_result"]["audit_stage"]["audit_run_id"]


def test_audit_runtime_is_not_indexed(tmp_path):
    index_root = prepare_audit_runtime(tmp_path)
    story = "outline-pipeline-fixture"
    run_audit_pipeline(tmp_path, index_root, story_id=story, executor=DeterministicAuditExecutor(), write_runtime=True)
    for path, identity in ((shared_index_path(index_root), ("__shared__", "global")), (story_index_path(index_root, story), (story, "main"))):
        rows = SqliteIndex(path).filter_documents(*identity, statuses=["runtime"])
        assert rows == []


def test_production_pipeline_has_no_default_fake(tmp_path):
    index_root = prepare_audit_runtime(tmp_path)
    with pytest.raises(AuditPipelineError) as caught:
        run_audit_pipeline(tmp_path, index_root, story_id="outline-pipeline-fixture", executor=None)
    assert "真实语义 Audit 阻塞" in str(caught.value)
