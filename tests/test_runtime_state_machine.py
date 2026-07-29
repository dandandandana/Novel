from __future__ import annotations

import pytest

from novel_rag.runtime import RuntimeOrchestrator, RuntimeOrchestratorError, RuntimeState, validate_transition
from tests.runtime_support import DeterministicRuntimeDriver, prepare_library, runtime_request


def test_fresh_task_reaches_stop_before_revision(tmp_path):
    library = prepare_library(tmp_path)
    driver = DeterministicRuntimeDriver()
    runtime = RuntimeOrchestrator(library, driver)

    result = runtime.start(runtime_request())

    task = result["runtime_result"]["task"]
    assert task["lifecycle"]["status"] == RuntimeState.STOP_BEFORE_REVISION.value
    assert task["stop"]["reason"] == "STOP_BEFORE_REVISION"
    assert task["safety"] == {"production_write_allowed": False, "runtime_index_allowed": False}
    assert driver.calls == ["ruler", "judgment", "generator_skeleton", "generator_rendering", "audit", "revision_plan"]


def test_state_machine_rejects_cross_stage_jump():
    with pytest.raises(RuntimeOrchestratorError) as caught:
        validate_transition(RuntimeState.PLAN_VALIDATED, RuntimeState.AUDIT_RUNNING)
    assert caught.value.code == "RUNTIME_INVALID_STATE_TRANSITION"


def test_validated_state_requires_formal_pass():
    with pytest.raises(RuntimeOrchestratorError):
        validate_transition(RuntimeState.RULER_RUNNING, RuntimeState.RULER_VALIDATED, {"status": "failed"})


@pytest.mark.parametrize("stage", ["ruler", "judgment", "generator_skeleton", "generator_rendering", "audit"])
def test_stage_failure_is_persisted_at_exact_stage(tmp_path, stage):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver(fail_stage=stage))
    with pytest.raises(RuntimeOrchestratorError):
        runtime.start(runtime_request())
    task = runtime.store.load("runtime-task-001", story_id="codex-e2e-fixture")["runtime_task"]
    assert task["lifecycle"]["status"] == "FAILED"
    assert task["lifecycle"]["current_stage"] == stage
    assert task["last_error"]["runtime_error"]["stage"] == stage


@pytest.mark.parametrize(
    ("stage", "pipeline_stage"),
    [("generator_skeleton", "skeleton_coverage_repair"), ("generator_rendering", "rendering_coverage_repair")],
)
def test_coverage_failure_evidence_remains_bound_to_generator_stage(tmp_path, stage, pipeline_stage):
    class CoverageFailureDriver(DeterministicRuntimeDriver):
        def execute(self, stage_id, task, artifacts, attempt_root):
            if stage_id == stage:
                raise RuntimeOrchestratorError(
                    "RUNTIME_STAGE_FAILED", "coverage validator failed", stage=stage,
                    task_id=task["task_id"], retryable=True,
                    details={"pipeline_stage": pipeline_stage},
                )
            return super().execute(stage_id, task, artifacts, attempt_root)

    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, CoverageFailureDriver())
    with pytest.raises(RuntimeOrchestratorError):
        runtime.start(runtime_request())
    task = runtime.store.load("runtime-task-001", story_id="codex-e2e-fixture")["runtime_task"]
    assert task["last_error"]["runtime_error"]["details"]["pipeline_stage"] == pipeline_stage
