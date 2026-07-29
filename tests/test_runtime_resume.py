from __future__ import annotations

from novel_rag.runtime import RuntimeOrchestrator
from novel_rag.runtime import RuntimeOrchestratorError, RuntimeState
from tests.runtime_support import DeterministicRuntimeDriver, prepare_library, runtime_request


def test_terminal_resume_is_zero_call_noop(tmp_path):
    library = prepare_library(tmp_path)
    driver = DeterministicRuntimeDriver()
    runtime = RuntimeOrchestrator(library, driver)
    runtime.start(runtime_request())
    root = runtime.store.task_root("codex-e2e-fixture", "runtime-task-001")
    before = {path.relative_to(root).as_posix(): (path.stat().st_mtime_ns, path.read_bytes()) for path in root.rglob("*") if path.is_file()}
    call_count = len(driver.calls)

    result = runtime.resume("runtime-task-001", story_id="codex-e2e-fixture")

    after = {path.relative_to(root).as_posix(): (path.stat().st_mtime_ns, path.read_bytes()) for path in root.rglob("*") if path.is_file()}
    assert result["runtime_result"]["already_at_terminal_boundary"] is True
    assert result["runtime_result"]["model_calls"] == 0
    assert len(driver.calls) == call_count
    assert after == before


def _simulate_crash_after_checkpoint(runtime, task_id, story_id, running_state, stage):
    value = runtime.store.load(task_id, story_id=story_id)
    task = value["runtime_task"]
    task["lifecycle"]["status"] = running_state.value
    task["lifecycle"]["current_stage"] = stage
    task["lifecycle"]["completed_at"] = None
    task["last_error"] = None
    task["stop"] = {"reason": None, "stage": None, "code": None}
    runtime.store.commit({"runtime_task": task})


def test_resume_from_plan_validated_does_not_rerun_planning(tmp_path):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver(fail_stage="generator_skeleton"))
    try:
        runtime.start(runtime_request())
    except RuntimeOrchestratorError:
        pass
    _simulate_crash_after_checkpoint(runtime, "runtime-task-001", "codex-e2e-fixture", RuntimeState.SKELETON_RUNNING, "generator_skeleton")
    driver = DeterministicRuntimeDriver()
    runtime.driver = driver
    runtime.resume("runtime-task-001", story_id="codex-e2e-fixture")
    assert driver.calls == ["generator_skeleton", "generator_rendering", "audit", "revision_plan"]


def test_resume_from_skeleton_validated_does_not_rerun_skeleton(tmp_path):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver(fail_stage="generator_rendering"))
    try:
        runtime.start(runtime_request())
    except RuntimeOrchestratorError:
        pass
    _simulate_crash_after_checkpoint(runtime, "runtime-task-001", "codex-e2e-fixture", RuntimeState.RENDERING_RUNNING, "generator_rendering")
    driver = DeterministicRuntimeDriver()
    runtime.driver = driver
    runtime.resume("runtime-task-001", story_id="codex-e2e-fixture")
    assert driver.calls == ["generator_rendering", "audit", "revision_plan"]


def test_resume_from_rendering_validated_runs_only_audit_and_plan(tmp_path):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver(fail_stage="audit"))
    try:
        runtime.start(runtime_request())
    except RuntimeOrchestratorError:
        pass
    _simulate_crash_after_checkpoint(runtime, "runtime-task-001", "codex-e2e-fixture", RuntimeState.AUDIT_RUNNING, "audit")
    driver = DeterministicRuntimeDriver()
    runtime.driver = driver
    runtime.resume("runtime-task-001", story_id="codex-e2e-fixture")
    assert driver.calls == ["audit", "revision_plan"]


def test_resume_from_audit_report_validated_builds_only_revision_plan(tmp_path):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver(fail_stage="revision_plan"))
    try:
        runtime.start(runtime_request())
    except RuntimeOrchestratorError:
        pass
    value = runtime.store.load("runtime-task-001", story_id="codex-e2e-fixture")
    task = value["runtime_task"]
    task["lifecycle"]["status"] = RuntimeState.AUDIT_REPORT_VALIDATED.value
    task["lifecycle"]["current_stage"] = "audit"
    task["last_error"] = None
    task["stop"] = {"reason": None, "stage": None, "code": None}
    runtime.store.commit({"runtime_task": task})
    driver = DeterministicRuntimeDriver()
    runtime.driver = driver
    runtime.resume("runtime-task-001", story_id="codex-e2e-fixture")
    assert driver.calls == ["revision_plan"]
