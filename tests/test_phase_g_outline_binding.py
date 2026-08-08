from __future__ import annotations

import copy
from pathlib import Path
from types import SimpleNamespace

import pytest

from novel_rag import planning as planning_module
from novel_rag.documents import RagDocument
from novel_rag.outline import OutlineStack, formal_document_sha256
from novel_rag.outline_middleware.contracts import sha256_value
from novel_rag.runtime_pipeline import ExistingPipelineRuntimeDriver


def _stack() -> OutlineStack:
    sources = (
        {
            "outline_level": "series",
            "document_id": "series-1",
            "document_key": "story|main|series|root",
            "version": "1.0",
            "document_sha256": "sha-series",
        },
        {
            "outline_level": "volume",
            "document_id": "volume-1",
            "document_key": "story|main|volume|1",
            "version": "1.0",
            "document_sha256": "sha-volume",
        },
        {
            "outline_level": "chapter",
            "document_id": "chapter-1",
            "document_key": "story|main|chapter|1|1",
            "version": "1.0",
            "document_sha256": "sha-chapter",
        },
    )
    return OutlineStack(
        {"story_id": "story", "timeline_id": "main", "volume": 1, "chapter": 1, "scene": None},
        sources,
        (),
        (),
    )


def _task(binding: dict) -> dict:
    return {
        "task_id": "task-1",
        "identity": {"story_id": "story", "timeline_id": "main"},
        "request": {
            "story_id": "story",
            "timeline_id": "main",
            "volume": 1,
            "chapter": 1,
            "scene": None,
            "outline_binding": binding,
        },
    }


def _binding(stack: OutlineStack) -> dict:
    return {
        "outline_snapshot_token": "token-a",
        "target": {"volume": 1, "chapter": 1, "scene": None},
        "documents": [
            {
                "level": row["outline_level"],
                "document_id": row["document_id"],
                "document_key": row["document_key"],
                "version": row["version"],
                "document_sha256": row["document_sha256"],
            }
            for row in stack.sources
        ],
    }


def _driver(monkeypatch: pytest.MonkeyPatch, preparation: SimpleNamespace, executor: object) -> ExistingPipelineRuntimeDriver:
    monkeypatch.setattr(planning_module, "snapshot_persistent_state", lambda *_args, **_kwargs: SimpleNamespace(digest="same"))
    monkeypatch.setattr(planning_module, "prepare_outline_for_planning", lambda *_args, **_kwargs: preparation)
    return ExistingPipelineRuntimeDriver(Path("."), Path("."), executor)


@pytest.mark.parametrize("field", ["document_id", "document_key", "version", "document_sha256"])
def test_binding_identity_mismatch_stops_before_ruler_executor(monkeypatch: pytest.MonkeyPatch, field: str, tmp_path: Path):
    stack = _stack()
    binding = _binding(stack)
    binding["documents"][1][field] = "changed"
    preparation = SimpleNamespace(stack=stack, stack_value={}, resolved_outline_contract={})
    executor = SimpleNamespace(records=[])
    driver = _driver(monkeypatch, preparation, executor)
    monkeypatch.setattr(planning_module, "select_active_modules", lambda *_args, **_kwargs: pytest.fail("module retrieval must not run"))

    with pytest.raises(planning_module.PlanningPipelineError) as caught:
        driver._ruler(_task(binding), {}, tmp_path)

    assert caught.value.code == "OUTLINE_BINDING_STALE"
    assert executor.records == []


def test_binding_target_mismatch_stops_before_ruler_executor(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    stack = _stack()
    binding = _binding(stack)
    binding["target"]["chapter"] = 2
    preparation = SimpleNamespace(stack=stack, stack_value={}, resolved_outline_contract={})
    executor = SimpleNamespace(records=[])
    driver = _driver(monkeypatch, preparation, executor)
    monkeypatch.setattr(planning_module, "select_active_modules", lambda *_args, **_kwargs: pytest.fail("module retrieval must not run"))

    with pytest.raises(planning_module.PlanningPipelineError) as caught:
        driver._ruler(_task(binding), {}, tmp_path)

    assert caught.value.code == "OUTLINE_BINDING_STALE"
    assert executor.records == []


def test_formal_document_sha_matches_formal_outline_view_digest():
    document = RagDocument(
        Path("outline.yaml"),
        {"document_key": "story|main|chapter|1|1", "version": "1.0"},
        {"outline": {"summary": "chapter"}},
    )
    formal_value = {"metadata": copy.deepcopy(document.metadata), **copy.deepcopy(document.body)}
    assert formal_document_sha256(document) == sha256_value(formal_value)
