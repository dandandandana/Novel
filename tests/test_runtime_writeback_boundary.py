from __future__ import annotations

import subprocess
import sys

import pytest

from novel_rag.runtime import RuntimeOrchestrator, RuntimeOrchestratorError, RuntimeState
from tests.runtime_support import DeterministicRuntimeDriver, prepare_library, runtime_request


def _set_writeback_state(runtime: RuntimeOrchestrator, state: RuntimeState) -> None:
    value = runtime.store.load("runtime-task-001", story_id="codex-e2e-fixture")
    task = value["runtime_task"]
    task["lifecycle"]["status"] = state.value
    runtime.store.commit({"runtime_task": task})


def test_runtime_import_does_not_load_writeback_manager():
    result = subprocess.run(
        [sys.executable, "-c", "import sys; import novel_rag.runtime; assert 'novel_rag.writeback_runtime' not in sys.modules"],
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stderr == ""


def test_resume_delegates_writeback_recovery_to_injected_callable(tmp_path):
    library = prepare_library(tmp_path)
    calls: list[tuple[str, str]] = []

    def recover(task_id: str, story_id: str) -> dict[str, object]:
        calls.append((task_id, story_id))
        return {"runtime_result": {"status": "WRITEBACK_COMMITTED", "recovered": True}}

    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver(), writeback_recoverer=recover)
    runtime.start(runtime_request())
    _set_writeback_state(runtime, RuntimeState.WRITEBACK_COMMITTING)

    result = runtime.resume("runtime-task-001", story_id="codex-e2e-fixture")

    assert result["runtime_result"]["recovered"] is True
    assert calls == [("runtime-task-001", "codex-e2e-fixture")]


def test_resume_requires_writeback_recoverer(tmp_path):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver())
    runtime.start(runtime_request())
    _set_writeback_state(runtime, RuntimeState.WRITEBACK_COMMITTED)

    with pytest.raises(RuntimeOrchestratorError) as caught:
        runtime.resume("runtime-task-001", story_id="codex-e2e-fixture")

    assert caught.value.code == "WRITEBACK_RECOVERY_UNAVAILABLE"
