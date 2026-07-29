from __future__ import annotations

import copy

import pytest

from novel_rag.runtime import RuntimeOrchestrator, RuntimeOrchestratorError
from tests.runtime_support import DeterministicRuntimeDriver, prepare_library, runtime_request


def test_checkpoints_only_reference_validated_artifacts(tmp_path):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver())
    task = runtime.start(runtime_request())["runtime_result"]["task"]
    known = {row["artifact_id"]: row for row in task["artifacts"]}
    assert task["checkpoints"]
    for checkpoint in task["checkpoints"]:
        for reference in checkpoint["artifacts"]:
            assert known[reference["artifact_id"]]["status"] == "validated"


def test_checkpoint_identity_mismatch_fails(tmp_path):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver())
    task = runtime.start(runtime_request())["runtime_result"]["task"]
    checkpoint = copy.deepcopy(task["checkpoints"][-1])
    checkpoint["identity_sha256"] = "0" * 64
    with pytest.raises(RuntimeOrchestratorError) as caught:
        runtime.store.validate_checkpoint({"runtime_task": task}, checkpoint)
    assert caught.value.code == "RUNTIME_CHECKPOINT_INVALID"
