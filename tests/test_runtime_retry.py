from __future__ import annotations

import dataclasses

import pytest

from novel_rag.runtime import STAGE_REGISTRY, RuntimeOrchestrator, RuntimeOrchestratorError
from tests.runtime_support import DeterministicRuntimeDriver, prepare_library, runtime_request


def test_retry_failed_audit_creates_new_attempt_without_overwrite(tmp_path):
    library = prepare_library(tmp_path)
    driver = DeterministicRuntimeDriver(fail_stage="audit", fail_times=1)
    runtime = RuntimeOrchestrator(library, driver)
    with pytest.raises(RuntimeOrchestratorError):
        runtime.start(runtime_request())
    root = runtime.store.task_root("codex-e2e-fixture", "runtime-task-001")
    attempt_one = (root / "attempts" / "audit" / "attempt-01" / "attempt.yaml").read_bytes()

    result = runtime.retry("runtime-task-001", story_id="codex-e2e-fixture", stage="audit")

    assert result["runtime_result"]["task"]["attempts"]["audit"] == 2
    assert (root / "attempts" / "audit" / "attempt-02" / "attempt.yaml").is_file()
    assert (root / "attempts" / "audit" / "attempt-01" / "attempt.yaml").read_bytes() == attempt_one


def test_revision_plan_deterministic_rebuild_reaches_terminal_without_upstream_calls(tmp_path):
    library = prepare_library(tmp_path)
    driver = DeterministicRuntimeDriver(fail_stage="revision_plan", fail_times=1)
    runtime = RuntimeOrchestrator(library, driver)
    with pytest.raises(RuntimeOrchestratorError):
        runtime.start(runtime_request())
    root = runtime.store.task_root("codex-e2e-fixture", "runtime-task-001")
    attempt_one = (root / "attempts" / "revision_plan" / "attempt-01" / "attempt.yaml").read_bytes()
    calls_before_rebuild = list(driver.calls)

    result = runtime.retry("runtime-task-001", story_id="codex-e2e-fixture", stage="revision_plan")
    task = result["runtime_result"]["task"]

    assert task["lifecycle"]["status"] == "STOP_BEFORE_REVISION"
    assert task["attempts"]["revision_plan"] == 2
    assert driver.calls[len(calls_before_rebuild):] == ["revision_plan"]
    assert (root / "attempts" / "revision_plan" / "attempt-01" / "attempt.yaml").read_bytes() == attempt_one
    assert (root / "attempts" / "revision_plan" / "attempt-02" / "attempt.yaml").is_file()
    plan_artifacts = [row for row in task["artifacts"] if row["artifact_type"] == "revision_plan"]
    assert [row["attempt"] for row in plan_artifacts] == [2]
    assert plan_artifacts[0]["status"] == "validated"


def test_revision_plan_rebuild_rejects_changed_audit_report_hash(tmp_path):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver(fail_stage="revision_plan"))
    with pytest.raises(RuntimeOrchestratorError):
        runtime.start(runtime_request())
    value = runtime.store.load("runtime-task-001", story_id="codex-e2e-fixture")
    task = value["runtime_task"]
    root = runtime.store.task_root("codex-e2e-fixture", "runtime-task-001")
    audit_report = next(row for row in task["artifacts"] if row["artifact_type"] == "audit_report")
    (root / audit_report["path"]).write_bytes(b"changed audit report\n")

    with pytest.raises(RuntimeOrchestratorError) as caught:
        runtime.retry("runtime-task-001", story_id="codex-e2e-fixture", stage="revision_plan")

    assert caught.value.code == "RUNTIME_RETRY_DEPENDENCY_CHANGED"
    assert not (root / "attempts" / "revision_plan" / "attempt-02").exists()


def test_retry_policy_never_still_rejects_failed_stage(tmp_path, monkeypatch):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver(fail_stage="audit"))
    with pytest.raises(RuntimeOrchestratorError):
        runtime.start(runtime_request())
    monkeypatch.setitem(STAGE_REGISTRY, "audit", dataclasses.replace(STAGE_REGISTRY["audit"], retry_policy="never"))

    with pytest.raises(RuntimeOrchestratorError) as caught:
        runtime.retry("runtime-task-001", story_id="codex-e2e-fixture", stage="audit")

    assert caught.value.code == "RUNTIME_RETRY_BLOCKED"


def test_successful_revision_plan_rebuild_cannot_create_redundant_attempt(tmp_path):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver(fail_stage="revision_plan", fail_times=1))
    with pytest.raises(RuntimeOrchestratorError):
        runtime.start(runtime_request())
    runtime.retry("runtime-task-001", story_id="codex-e2e-fixture", stage="revision_plan")
    root = runtime.store.task_root("codex-e2e-fixture", "runtime-task-001")

    with pytest.raises(RuntimeOrchestratorError) as caught:
        runtime.retry("runtime-task-001", story_id="codex-e2e-fixture", stage="revision_plan")

    assert caught.value.code == "RUNTIME_RETRY_BLOCKED"
    assert not (root / "attempts" / "revision_plan" / "attempt-03").exists()


def test_revision_plan_rebuild_requires_runtime_only_safety_boundary(tmp_path):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver(fail_stage="revision_plan"))
    with pytest.raises(RuntimeOrchestratorError):
        runtime.start(runtime_request())
    root = runtime.store.task_root("codex-e2e-fixture", "runtime-task-001")
    manifest = root / "task.yaml"
    value = runtime.store.load("runtime-task-001", story_id="codex-e2e-fixture")
    value["runtime_task"]["safety"]["production_write_allowed"] = True
    runtime.store.commit(value)

    with pytest.raises(RuntimeOrchestratorError) as caught:
        runtime.retry("runtime-task-001", story_id="codex-e2e-fixture", stage="revision_plan")

    assert caught.value.code == "RUNTIME_RETRY_BLOCKED"
    assert manifest.is_file()
    assert not (root / "attempts" / "revision_plan" / "attempt-02").exists()


@pytest.mark.parametrize(
    ("identity_field", "changed_value"),
    (("story_id", "other-story"), ("timeline_id", "other-timeline"), ("task_id", "other-task")),
)
def test_revision_plan_rebuild_requires_request_identity_consistency(tmp_path, identity_field, changed_value):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver(fail_stage="revision_plan"))
    with pytest.raises(RuntimeOrchestratorError):
        runtime.start(runtime_request())
    value = runtime.store.load("runtime-task-001", story_id="codex-e2e-fixture")
    value["runtime_task"]["request"][identity_field] = changed_value
    runtime.store.commit(value)
    root = runtime.store.task_root("codex-e2e-fixture", "runtime-task-001")

    with pytest.raises(RuntimeOrchestratorError) as caught:
        runtime.retry("runtime-task-001", story_id="codex-e2e-fixture", stage="revision_plan")

    assert caught.value.code == "RUNTIME_RETRY_BLOCKED"
    assert not (root / "attempts" / "revision_plan" / "attempt-02").exists()


def test_revision_plan_rebuild_requires_formally_validated_audit_report(tmp_path):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver(fail_stage="revision_plan"))
    with pytest.raises(RuntimeOrchestratorError):
        runtime.start(runtime_request())
    value = runtime.store.load("runtime-task-001", story_id="codex-e2e-fixture")
    audit_report = next(row for row in value["runtime_task"]["artifacts"] if row["artifact_type"] == "audit_report")
    audit_report["status"] = "created"
    runtime.store.commit(value)
    root = runtime.store.task_root("codex-e2e-fixture", "runtime-task-001")

    with pytest.raises(RuntimeOrchestratorError) as caught:
        runtime.retry("runtime-task-001", story_id="codex-e2e-fixture", stage="revision_plan")

    assert caught.value.code == "RUNTIME_RETRY_DEPENDENCY_CHANGED"
    assert not (root / "attempts" / "revision_plan" / "attempt-02").exists()


def test_resume_failed_task_is_not_retry(tmp_path):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver(fail_stage="judgment"))
    with pytest.raises(RuntimeOrchestratorError):
        runtime.start(runtime_request())
    with pytest.raises(RuntimeOrchestratorError) as caught:
        runtime.resume("runtime-task-001", story_id="codex-e2e-fixture")
    assert caught.value.code == "RUNTIME_RESUME_BLOCKED"


def test_duplicate_start_does_not_create_second_task(tmp_path):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver())
    runtime.start(runtime_request())
    before = runtime.list(story_id="codex-e2e-fixture")["runtime_tasks"]
    with pytest.raises(RuntimeOrchestratorError) as caught:
        runtime.start(runtime_request())
    assert caught.value.code == "RUNTIME_TASK_ALREADY_EXISTS"
    assert runtime.list(story_id="codex-e2e-fixture")["runtime_tasks"] == before


def test_inspect_list_and_cleanup_dry_run_are_read_only(tmp_path):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver(fail_stage="audit"))
    with pytest.raises(RuntimeOrchestratorError):
        runtime.start(runtime_request())
    root = runtime.store.task_root("codex-e2e-fixture", "runtime-task-001")
    before = {path.relative_to(root).as_posix(): (path.stat().st_mtime_ns, path.read_bytes()) for path in root.rglob("*") if path.is_file()}

    inspection = runtime.inspect("runtime-task-001", story_id="codex-e2e-fixture")
    listed = runtime.list(story_id="codex-e2e-fixture")
    cleanup = runtime.cleanup(story_id="codex-e2e-fixture", dry_run=True)

    after = {path.relative_to(root).as_posix(): (path.stat().st_mtime_ns, path.read_bytes()) for path in root.rglob("*") if path.is_file()}
    assert inspection["runtime_inspection"]["status"] == "FAILED"
    assert listed["runtime_tasks"][0]["task_id"] == "runtime-task-001"
    assert cleanup["runtime_cleanup"]["dry_run"] is True
    assert cleanup["runtime_cleanup"]["removed_temporary_files"] == []
    assert after == before
