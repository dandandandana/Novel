from __future__ import annotations

import pytest

from novel_rag.runtime import RuntimeOrchestrator, RuntimeOrchestratorError, RuntimeTaskLock, new_runtime_task
from tests.runtime_support import DeterministicRuntimeDriver, prepare_library, runtime_request


def test_cancel_preserves_task_and_blocks_resume(tmp_path):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver())
    runtime.store.create(new_runtime_task(runtime_request()))

    cancelled = runtime.cancel("runtime-task-001", story_id="codex-e2e-fixture")

    assert cancelled["runtime_task"]["lifecycle"]["status"] == "CANCELLED"
    assert runtime.store.task_root("codex-e2e-fixture", "runtime-task-001").exists()
    with pytest.raises(RuntimeOrchestratorError) as caught:
        runtime.resume("runtime-task-001", story_id="codex-e2e-fixture")
    assert caught.value.code == "RUNTIME_CANCELLED"


def test_cancel_during_active_lock_records_request_and_orchestrator_honors_it(tmp_path):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver())
    value = runtime.store.create(new_runtime_task(runtime_request()))
    task = value["runtime_task"]
    root = runtime.store.task_root("codex-e2e-fixture", "runtime-task-001")
    lock = RuntimeTaskLock(root)
    lock.acquire()
    try:
        result = runtime.cancel("runtime-task-001", story_id="codex-e2e-fixture")
        assert result["runtime_cancel"]["status"] == "cancellation_requested"
    finally:
        lock.release()
    # Simulate the owning orchestrator reaching its next deterministic boundary.
    value = runtime.store.load("runtime-task-001", story_id="codex-e2e-fixture", recover=True)
    from novel_rag.runtime import RuntimeState, transition_task
    value = transition_task(value, RuntimeState.PLANNING, stage="planning")
    value = runtime.store.commit(value)
    result = runtime._advance(value)
    assert result["runtime_result"]["task"]["lifecycle"]["status"] == "CANCELLED"
    assert root.exists()
