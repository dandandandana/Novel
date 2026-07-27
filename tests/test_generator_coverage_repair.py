from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import yaml

from novel_rag.generator import GeneratorPipelineError, run_generator_skeleton_pipeline

from .generator_support import DeterministicGeneratorExecutor, initialize_generator_library, prepare_generator_runtime


STORY = "outline-pipeline-fixture"


def _prepared(tmp_path):
    index = initialize_generator_library(tmp_path)
    prepare_generator_runtime(tmp_path)
    return index


def test_missing_nodes_triggers_exactly_one_coverage_only_repair_and_opens_gate(tmp_path):
    index = _prepared(tmp_path)
    executor = DeterministicGeneratorExecutor(
        skeleton_mode="missing_nodes_root",
        supports_coverage_repair=True,
    )
    result = run_generator_skeleton_pipeline(tmp_path, index, story_id=STORY, executor=executor, write_runtime=True)
    root = tmp_path / "stories" / STORY / "runtime/current-task"
    evidence = tmp_path / "stories" / STORY / "runtime/attempts" / result["generator_skeleton_result"]["task_identity"]["request_id"] / "generator"
    assert executor.calls == ["generator_skeleton", "generator_skeleton_coverage_repair"]
    assert result["generator_skeleton_result"]["coverage_repair"]["applied"] is True
    assert result["generator_skeleton_result"]["stop_reason"] == "STOP_BEFORE_RENDERING"
    assert (root / "skeleton-draft.md").is_file()
    assert (evidence / "raw-skeleton-response-attempt-01.json").is_file()
    assert (evidence / "coverage-repair-request-attempt-02.yaml").is_file()
    assert (evidence / "raw-coverage-repair-attempt-02.json").is_file()
    attempt_text = (evidence / "skeleton-draft-attempt-01.md").read_text(encoding="utf-8")
    final_text = (evidence / "skeleton-draft.md").read_text(encoding="utf-8")
    assert hashlib.sha256(attempt_text.encode()).digest() == hashlib.sha256(final_text.encode()).digest()


@pytest.mark.parametrize(
    "repair_mode",
    [
        "change_importance",
        "change_treatment",
        "change_merge",
        "change_draft_hash",
        "whole_draft",
        "missing_in_draft",
        "extra_root",
    ],
)
def test_illegal_or_semantically_false_repair_fails_and_never_writes_skeleton_runtime(tmp_path, repair_mode):
    index = _prepared(tmp_path)
    root = tmp_path / "stories" / STORY / "runtime/current-task"
    before = {path.name for path in root.iterdir()}
    executor = DeterministicGeneratorExecutor(
        skeleton_mode="missing_nodes_root",
        supports_coverage_repair=True,
        coverage_repair_mode=repair_mode,
    )
    with pytest.raises(GeneratorPipelineError) as caught:
        run_generator_skeleton_pipeline(tmp_path, index, story_id=STORY, executor=executor, write_runtime=True)
    assert caught.value.code == "GENERATOR_COVERAGE_REPAIR_FAILED"
    assert executor.calls == ["generator_skeleton", "generator_skeleton_coverage_repair"]
    assert {path.name for path in root.iterdir()} == before
    assert not (root / "skeleton-draft.md").exists()
