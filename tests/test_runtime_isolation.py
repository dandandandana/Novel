from __future__ import annotations

import copy

import pytest

from novel_rag.layout import classify_document_path
from novel_rag.runtime import RuntimeOrchestrator, RuntimeOrchestratorError
from tests.runtime_support import DeterministicRuntimeDriver, prepare_library, runtime_request


def test_runtime_paths_are_not_indexable_documents(tmp_path):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver())
    runtime.start(runtime_request())
    manifest = runtime.store.task_root("codex-e2e-fixture", "runtime-task-001") / "task.yaml"
    assert classify_document_path(library, manifest) == ("unknown", None)


def test_artifact_cannot_be_rebound_to_other_timeline(tmp_path):
    library = prepare_library(tmp_path)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver())
    task = runtime.start(runtime_request())["runtime_result"]["task"]
    artifact = copy.deepcopy(task["artifacts"][0])
    task["identity"]["timeline_id"] = "alternate"
    # Recompute only the task identity digest; the old artifact id remains bound
    # to the original timeline and must therefore fail verification.
    from novel_rag.runtime import _identity_digest
    task["identity_sha256"] = _identity_digest(task["identity"])
    with pytest.raises(RuntimeOrchestratorError) as caught:
        runtime.store.verify_artifact({"runtime_task": task}, artifact)
    assert caught.value.code == "RUNTIME_ARTIFACT_HASH_MISMATCH"
