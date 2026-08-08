from __future__ import annotations

import pytest

from novel_rag.runtime import RuntimeOrchestrator, RuntimeOrchestratorError
from tests.runtime_support import DeterministicRuntimeDriver, prepare_library, runtime_request


def test_artifacts_are_hash_bound_and_runtime_only(tmp_path):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver())
    task = runtime.start(runtime_request())["runtime_result"]["task"]

    assert task["artifacts"]
    assert all(row["runtime_only"] is True for row in task["artifacts"])
    assert all(len(row["sha256"]) == 64 for row in task["artifacts"])
    assert all(row["status"] == "validated" for row in task["artifacts"])


def test_modified_artifact_is_rejected(tmp_path):
    library = prepare_library(tmp_path)
    driver = DeterministicRuntimeDriver(fail_stage="generator_skeleton")
    runtime = RuntimeOrchestrator(library, driver)
    with pytest.raises(RuntimeOrchestratorError):
        runtime.start(runtime_request())
    task = runtime.store.load("runtime-task-001", story_id="codex-e2e-fixture")["runtime_task"]
    artifact = next(row for row in task["artifacts"] if row["artifact_type"] == "generation_plan")
    root = runtime.store.task_root("codex-e2e-fixture", "runtime-task-001")
    (root / artifact["path"]).write_text("tampered", encoding="utf-8")

    with pytest.raises(RuntimeOrchestratorError) as caught:
        runtime.retry("runtime-task-001", story_id="codex-e2e-fixture", stage="generator_skeleton")
    assert caught.value.code == "RUNTIME_RETRY_DEPENDENCY_CHANGED"


def test_resume_preserves_artifact_hash_mismatch_error(tmp_path):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver(fail_stage="generator_skeleton"))
    with pytest.raises(RuntimeOrchestratorError):
        runtime.start(runtime_request())
    value = runtime.store.load("runtime-task-001", story_id="codex-e2e-fixture")
    task = value["runtime_task"]
    task["lifecycle"]["status"] = "SKELETON_RUNNING"
    task["lifecycle"]["current_stage"] = "generator_skeleton"
    task["last_error"] = None
    task["stop"] = {"reason": None, "stage": None, "code": None}
    runtime.store.commit({"runtime_task": task})
    artifact = next(row for row in task["artifacts"] if row["artifact_type"] == "generation_plan")
    path = runtime.store.task_root("codex-e2e-fixture", "runtime-task-001") / artifact["path"]
    path.write_bytes(path.read_bytes() + b"tampered")

    with pytest.raises(RuntimeOrchestratorError) as caught:
        runtime.resume("runtime-task-001", story_id="codex-e2e-fixture")

    assert caught.value.code == "RUNTIME_ARTIFACT_HASH_MISMATCH"
