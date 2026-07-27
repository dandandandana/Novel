from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

import novel_rag.generator as generator_module
from novel_rag.generator import (
    GENERATOR_RUNTIME_FILES,
    GeneratorPipelineError,
    inspect_generator,
    run_generator_rendering_pipeline,
    run_generator_skeleton_pipeline,
    validate_generator_input_runtime,
    validate_generator_rendering_runtime,
    validate_generator_skeleton_runtime,
)
from novel_rag.planning import snapshot_persistent_state
from novel_rag.service import load_valid_documents
from novel_rag.index import rebuild_isolated_indexes, SqliteIndex
from novel_rag.documents import registered_story_ids
from novel_rag.layout import shared_index_path, story_index_path

from .generator_support import (
    DeterministicGeneratorExecutor,
    initialize_generator_library,
    prepare_generator_runtime,
)


STORY = "outline-pipeline-fixture"


def _prepared(tmp_path):
    index = initialize_generator_library(tmp_path)
    prepare_generator_runtime(tmp_path)
    return index


def _tree_manifest(root: Path) -> dict[str, tuple[int, str]]:
    return {
        path.relative_to(root).as_posix(): (
            path.stat().st_size,
            hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        for path in sorted(root.rglob("*")) if path.is_file()
    }


def test_full_fake_runtime_is_atomic_and_stops_before_audit(tmp_path):
    index = _prepared(tmp_path)
    executor = DeterministicGeneratorExecutor()
    skeleton = run_generator_skeleton_pipeline(
        tmp_path, index, story_id=STORY, executor=executor, write_runtime=True
    )
    root = tmp_path / "stories" / STORY / "runtime/current-task"
    assert skeleton["generator_skeleton_result"]["stop_reason"] == "STOP_BEFORE_RENDERING"
    assert set(GENERATOR_RUNTIME_FILES) - {"rendered-draft.md", "rendering-validation.yaml"} <= {path.name for path in root.iterdir()}
    assert validate_generator_input_runtime(tmp_path, index, story_id=STORY)["generator_input_validation"]["valid"]
    assert validate_generator_skeleton_runtime(tmp_path, index, story_id=STORY)["skeleton_validation"]["valid"]
    rendering = run_generator_rendering_pipeline(
        tmp_path, index, story_id=STORY, executor=executor, write_runtime=True
    )
    assert set(GENERATOR_RUNTIME_FILES) <= {path.name for path in root.iterdir()}
    runtime = validate_generator_rendering_runtime(tmp_path, index, story_id=STORY)
    assert rendering["generator_rendering_result"]["stop_reason"] == "STOP_BEFORE_AUDIT"
    assert runtime["generator_stage"]["next_stage"] == "audit"
    assert runtime["generator_stage"]["audit_executed"] is False
    assert executor.calls == ["generator_skeleton", "generator_rendering"]


def test_skeleton_failure_never_runs_rendering_or_writes_partial_runtime(tmp_path):
    index = _prepared(tmp_path)
    executor = DeterministicGeneratorExecutor(skeleton_mode="missing_coverage")
    root = tmp_path / "stories" / STORY / "runtime/current-task"
    before = _tree_manifest(root)
    with pytest.raises(GeneratorPipelineError):
        run_generator_skeleton_pipeline(
            tmp_path, index, story_id=STORY, executor=executor, write_runtime=True
        )
    assert executor.calls == ["generator_skeleton"]
    assert _tree_manifest(root) == before
    assert not any((root / filename).exists() for filename in GENERATOR_RUNTIME_FILES)


def test_rendering_failure_preserves_complete_skeleton_runtime(tmp_path):
    index = _prepared(tmp_path)
    run_generator_skeleton_pipeline(
        tmp_path, index, story_id=STORY, executor=DeterministicGeneratorExecutor(), write_runtime=True
    )
    root = tmp_path / "stories" / STORY / "runtime/current-task"
    before = _tree_manifest(root)
    executor = DeterministicGeneratorExecutor(rendering_mode="unauthorized_a")
    with pytest.raises(GeneratorPipelineError) as caught:
        run_generator_rendering_pipeline(
            tmp_path, index, story_id=STORY, executor=executor, write_runtime=True
        )
    assert caught.value.code == "GENERATOR_UNAUTHORIZED_A_ENHANCEMENT"
    assert executor.calls == ["generator_rendering"]
    assert _tree_manifest(root) == before
    assert not (root / "rendered-draft.md").exists()


def test_runtime_writer_rolls_back_when_staging_write_fails(tmp_path, monkeypatch):
    index = _prepared(tmp_path)
    root = tmp_path / "stories" / STORY / "runtime/current-task"
    before = _tree_manifest(root)
    original = generator_module._write_yaml

    def fail_on_validation(path, value):
        if path.name == "skeleton-validation.yaml":
            raise OSError("fixture staging failure")
        return original(path, value)

    monkeypatch.setattr(generator_module, "_write_yaml", fail_on_validation)
    with pytest.raises(OSError):
        run_generator_skeleton_pipeline(
            tmp_path, index, story_id=STORY, executor=DeterministicGeneratorExecutor(), write_runtime=True
        )
    assert _tree_manifest(root) == before
    assert not list((root.parent).glob(".generator-*"))


def test_inspect_is_read_only_and_never_calls_a_model(tmp_path):
    index = _prepared(tmp_path)
    root = tmp_path / "stories" / STORY / "runtime/current-task"
    before = _tree_manifest(root)
    result = inspect_generator(tmp_path, index, story_id=STORY)["generator_inspection"]
    assert result["model_called"] is False
    assert result["runtime_written"] is False
    assert result["executor"]["production_fake_available"] is False
    assert _tree_manifest(root) == before


def test_runtime_drafts_are_never_loaded_or_indexed(tmp_path):
    index = _prepared(tmp_path)
    executor = DeterministicGeneratorExecutor()
    run_generator_skeleton_pipeline(tmp_path, index, story_id=STORY, executor=executor, write_runtime=True)
    run_generator_rendering_pipeline(tmp_path, index, story_id=STORY, executor=executor, write_runtime=True)
    documents, issues = load_valid_documents(tmp_path)
    assert not issues
    assert all("runtime" not in path.path.parts for path in documents)
    rebuild_isolated_indexes(index, documents, registered_story_ids(tmp_path))
    indexed = SqliteIndex(shared_index_path(index)).filter_documents("__shared__", "global", statuses=["active", "runtime"])
    indexed += SqliteIndex(story_index_path(index, STORY)).filter_documents(STORY, "main", statuses=["active", "canon", "runtime"])
    assert all("runtime/current-task" not in row.source_file.replace("\\", "/") for row in indexed)
    assert all(row.document_type != "runtime_artifact" for row in indexed)


def test_generator_runtime_does_not_modify_formal_data_or_indexes(tmp_path):
    index = _prepared(tmp_path)
    before = snapshot_persistent_state(tmp_path, index, STORY)
    executor = DeterministicGeneratorExecutor()
    run_generator_skeleton_pipeline(tmp_path, index, story_id=STORY, executor=executor, write_runtime=True)
    run_generator_rendering_pipeline(tmp_path, index, story_id=STORY, executor=executor, write_runtime=True)
    after = snapshot_persistent_state(tmp_path, index, STORY)
    assert before.as_dict() == after.as_dict()


def test_production_cli_has_no_fake_and_reports_missing_real_executor(tmp_path):
    _prepared(tmp_path)
    command = [
        sys.executable,
        "-m",
        "novel_rag.cli",
        "--library",
        str(tmp_path),
        "generator",
        "run-skeleton",
        "--story-id",
        STORY,
    ]
    completed = subprocess.run(command, cwd=Path(__file__).parents[1], text=True, encoding="utf-8", capture_output=True)
    assert completed.returncode == 1
    assert "GENERATOR_SKELETON_EXECUTION_FAILED" in completed.stdout
    assert "No real executor is configured" in completed.stdout
    help_result = subprocess.run(
        [sys.executable, "-m", "novel_rag.cli", "generator", "run-skeleton", "--help"],
        cwd=Path(__file__).parents[1], text=True, encoding="utf-8", capture_output=True,
    )
    assert "fake" not in help_result.stdout.lower()


@pytest.mark.parametrize(
    ("mode", "code", "retryable"),
    [
        ("timeout", "GENERATOR_SKELETON_EXECUTION_FAILED", True),
        ("provider_failure", "GENERATOR_SKELETON_EXECUTION_FAILED", True),
        ("workspace_violation", "WORKSPACE_VIOLATION", False),
    ],
)
def test_executor_failures_are_structured(tmp_path, mode, code, retryable):
    index = _prepared(tmp_path)
    with pytest.raises(GeneratorPipelineError) as caught:
        run_generator_skeleton_pipeline(
            tmp_path,
            index,
            story_id=STORY,
            executor=DeterministicGeneratorExecutor(skeleton_mode=mode),
        )
    assert caught.value.code == code
    assert caught.value.retryable is retryable
