from __future__ import annotations

import yaml
import pytest

from novel_rag.runtime import RuntimeOrchestrator, RuntimeState, transition_task
from tests.runtime_support import DeterministicRuntimeDriver, prepare_library, runtime_request
from novel_rag.runtime import StageOutcome


def test_crash_recovery_uses_last_committed_checkpoint(tmp_path):
    library = prepare_library(tmp_path)
    failing = DeterministicRuntimeDriver(fail_stage="generator_skeleton")
    runtime = RuntimeOrchestrator(library, failing)
    try:
        runtime.start(runtime_request())
    except Exception:
        pass
    value = runtime.store.load("runtime-task-001", story_id="codex-e2e-fixture")
    task = value["runtime_task"]
    # Simulate a crash after the FAILED evidence was externally cleared and the
    # next running state committed, but before any validated output commit.
    task["lifecycle"]["status"] = RuntimeState.SKELETON_RUNNING.value
    task["lifecycle"]["current_stage"] = "generator_skeleton"
    task["last_error"] = None
    task["stop"] = {"reason": None, "stage": None, "code": None}
    runtime.store.commit({"runtime_task": task})
    root = runtime.store.task_root("codex-e2e-fixture", "runtime-task-001")
    (root / "orphan.tmp").write_text("partial", encoding="utf-8")
    runtime.driver = DeterministicRuntimeDriver()

    result = runtime.resume("runtime-task-001", story_id="codex-e2e-fixture")

    assert result["runtime_result"]["task"]["lifecycle"]["status"] == "STOP_BEFORE_REVISION"
    assert not (root / "orphan.tmp").exists()


def test_manifest_is_authoritative_over_derived_artifact_registry(tmp_path):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver())
    runtime.start(runtime_request())
    root = runtime.store.task_root("codex-e2e-fixture", "runtime-task-001")
    (root / "artifacts.yaml").write_text("artifacts: []\n", encoding="utf-8")

    value = runtime.store.load("runtime-task-001", story_id="codex-e2e-fixture", recover=True)

    assert len(value["runtime_task"]["artifacts"]) > 0
    assert "artifact_id" in (root / "artifacts.yaml").read_text(encoding="utf-8")


def test_coverage_repair_subattempt_survives_coverage_state_commit(tmp_path):
    class RepairCountingDriver(DeterministicRuntimeDriver):
        def execute(self, stage_id, task, artifacts, attempt_root):
            outcome = super().execute(stage_id, task, artifacts, attempt_root)
            if stage_id != "generator_skeleton":
                return outcome
            (attempt_root / "coverage-repair-request-attempt-02.yaml").write_text("repair: true\n", encoding="utf-8")
            return StageOutcome(
                outcome.artifacts, outcome.validation, outcome.raw_response,
                outcome.parsed_response, outcome.canonicalized_response,
                outcome.executor, {"skeleton_coverage_repair": 1},
            )

    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, RepairCountingDriver())
    task = runtime.start(runtime_request())["runtime_result"]["task"]
    assert task["attempts"]["skeleton_coverage_repair"] == 1


def test_reconcile_subattempt_counter_uses_immutable_request_evidence(tmp_path):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver())
    task = runtime.start(runtime_request())["runtime_result"]["task"]
    root = runtime.store.task_root("codex-e2e-fixture", "runtime-task-001")
    evidence = root / "attempts" / "generator_skeleton" / "attempt-01" / "coverage-repair-request-attempt-02.yaml"
    evidence.write_text("repair: true\n", encoding="utf-8")
    assert task["attempts"]["skeleton_coverage_repair"] == 0
    repaired = runtime.store.reconcile_subattempt_counters({"runtime_task": task})
    assert repaired["reconciled"] is True
    assert repaired["runtime_task"]["attempts"]["skeleton_coverage_repair"] == 1


@pytest.mark.parametrize(
    "crash_window",
    [
        "after_model_return",
        "after_artifact_write",
        "before_validator",
        "after_validator",
        "before_checkpoint",
        "before_state_commit",
    ],
)
def test_crash_windows_resume_from_last_legal_commit(tmp_path, crash_window):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver(fail_stage="generator_skeleton"))
    with pytest.raises(Exception):
        runtime.start(runtime_request())
    value = runtime.store.load("runtime-task-001", story_id="codex-e2e-fixture")
    task = value["runtime_task"]
    root = runtime.store.task_root("codex-e2e-fixture", "runtime-task-001")
    task["lifecycle"]["status"] = RuntimeState.SKELETON_RUNNING.value
    task["lifecycle"]["current_stage"] = "generator_skeleton"
    task["last_error"] = None
    task["stop"] = {"reason": None, "stage": None, "code": None}
    runtime.store.commit({"runtime_task": task})
    attempt = root / "attempts" / "generator_skeleton" / "attempt-01"
    artifact_dir = root / "artifacts" / "generator_skeleton" / "attempt-01"
    attempt.mkdir(parents=True, exist_ok=True)
    if crash_window in {"after_model_return", "after_artifact_write", "before_validator", "after_validator", "before_checkpoint", "before_state_commit"}:
        (attempt / "crash-raw-response.json").write_text('{"returned":true}\n', encoding="utf-8")
    if crash_window in {"after_artifact_write", "before_validator", "after_validator", "before_checkpoint", "before_state_commit"}:
        artifact_dir.mkdir(parents=True, exist_ok=True)
        (artifact_dir / "orphan-skeleton.yaml").write_text("orphan: true\n", encoding="utf-8")
    if crash_window in {"before_validator", "after_validator", "before_checkpoint", "before_state_commit"}:
        (attempt / "crash-parsed-response.yaml").write_text("parsed: true\n", encoding="utf-8")
    if crash_window in {"after_validator", "before_checkpoint", "before_state_commit"}:
        (attempt / "crash-validation.yaml").write_text("validation:\n  status: passed\n", encoding="utf-8")
    if crash_window in {"before_checkpoint", "before_state_commit"}:
        (root / "checkpoints" / "orphan-skeleton-checkpoint.yaml").write_text(
            "checkpoint:\n  state: SKELETON_VALIDATED\n  committed: false\n", encoding="utf-8"
        )
    if crash_window == "before_state_commit":
        # Simulate a derived registry write that landed before task.yaml. The
        # authoritative manifest remains at the prior running state.
        (root / "artifacts.yaml").write_text(
            yaml.safe_dump({"artifacts": [{"artifact_id": "orphan-uncommitted"}]}), encoding="utf-8"
        )
    runtime.driver = DeterministicRuntimeDriver()

    result = runtime.resume("runtime-task-001", story_id="codex-e2e-fixture")

    final_task = result["runtime_result"]["task"]
    assert final_task["lifecycle"]["status"] == "STOP_BEFORE_REVISION"
    assert all(row.get("artifact_id") != "orphan-uncommitted" for row in final_task["artifacts"])
    assert all(row.get("checkpoint_id") != "orphan-skeleton-checkpoint" for row in final_task["checkpoints"])
    assert final_task["attempts"]["generator_skeleton"] == 2
