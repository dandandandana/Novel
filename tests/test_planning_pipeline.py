from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from novel_rag.index import SqliteIndex
from novel_rag.layout import PLANNING_ARTIFACT_FILES, planning_current_task_root
from novel_rag.planning import (
    PlanningPipelineError,
    build_planning_request,
    inspect_planning_pipeline,
    run_planning_pipeline,
    snapshot_persistent_state,
    validate_planning_runtime,
)
from novel_rag.service import load_valid_documents
from tests.planning_support import (
    DeterministicPlanningExecutor,
    SERIES_MARKER,
    VOLUME_MARKER,
    import_planning_outlines,
    initialize_planning_library,
    rebuild_fixture_indexes,
)


STORY = "outline-pipeline-fixture"


def request(story_id: str = STORY, **overrides):
    values = dict(story_id=story_id, timeline_id="main", volume=4, chapter=18, target_length=8000)
    values.update(overrides)
    return build_planning_request(**values)


@pytest.fixture
def planning_env(tmp_path):
    index_root = initialize_planning_library(tmp_path)
    import_planning_outlines(tmp_path, index_root)
    return tmp_path, index_root


def _run(root: Path, index_root: Path, executor=None, **kwargs):
    return run_planning_pipeline(
        root, index_root, request(), executor=executor or DeterministicPlanningExecutor(), **kwargs
    )["planning_result"]


def _node_map(result):
    return {
        node["source_event_id"]: node
        for scene in result["generation_plan"]["scenes"]
        for node in scene["nodes"]
    }


def _source_nodes(result):
    return [
        node for node in result["resolved_outline_contract"]["outline_nodes"]
        if node["scope"] == "chapter"
    ]


def test_full_three_level_stack_without_scene_runs_to_generation_plan(planning_env):
    root, index_root = planning_env
    result = _run(root, index_root)
    assert [row["outline_level"] for row in result["outline_stack"]["sources"]] == ["series", "volume", "chapter"]
    assert "scene" not in {row["outline_level"] for row in result["outline_stack"]["sources"]}
    assert result["outline_stack"]["dynamic_scene_planning"] is True
    assert result["generation_plan"]["scenes"]
    assert result["next_stage"] == "generator"
    assert result["generator_executed"] is False
    assert not list((root / f"stories/{STORY}/outline/scenes").rglob("*.yaml"))


def test_series_and_volume_markers_reach_ruler_and_execution_provenance(planning_env):
    root, index_root = planning_env
    result = _run(root, index_root)
    contract = result["resolved_outline_contract"]
    inherited = set(result["execution_contract"]["outline_binding"]["inherited_constraint_ids"])
    assert SERIES_MARKER in inherited and VOLUME_MARKER in inherited
    assert SERIES_MARKER in yaml.safe_dump(result["ruler_input"], allow_unicode=True)
    assert VOLUME_MARKER in yaml.safe_dump(result["ruler_input"], allow_unicode=True)
    assert {row["outline_level"] for row in contract["source_trace"]} == {"series", "volume", "chapter"}


def test_all_ten_nodes_have_exactly_one_coverage_and_no_average(planning_env):
    root, index_root = planning_env
    result = _run(root, index_root)
    coverage = result["generation_plan"]["outline_coverage"]
    assert coverage["expected_node_count"] == coverage["covered_node_count"] == 10
    assert len({row["outline_node_id"] for row in coverage["nodes"]}) == 10
    validation = result["validation"]["generation_plan"]
    assert validation["no_average"] is True
    assert len(validation["importance_levels"]) > 1
    assert len(validation["treatments"]) > 1
    assert len(validation["relative_weights"]) > 1


def test_postwar_semantic_core_information_and_compression(planning_env):
    root, index_root = planning_env
    result = _run(root, index_root)
    source = _source_nodes(result)
    planned = _node_map(result)
    node7 = planned[source[6]["node_id"]]
    node8 = planned[source[7]["node_id"]]
    assert node8["importance"] in {"S", "A"} and node8["treatment"] == "expand"
    assert "确定关系" in result["generation_plan"]["chapter_core"]["primary_character_change"]
    assert node7["importance"] != "C" and "故尊复现" in node7["information_release"]
    assert any(node["treatment"] in {"merge", "compress"} for node in planned.values())
    assert source[8]["node_id"] in planned and source[9]["node_id"] in planned


@pytest.mark.parametrize(
    ("mode", "code", "retryable"),
    [
        ("malformed", "RULER_OUTPUT_INVALID", False),
        ("timeout", "RULER_EXECUTION_FAILED", True),
        ("provider_failure", "RULER_EXECUTION_FAILED", True),
        ("workspace_violation", "WORKSPACE_VIOLATION", False),
        ("missing_node_coverage", "RULER_NODE_COVERAGE_INCOMPLETE", False),
        ("blocking_unknown", "RULER_OUTPUT_INVALID", False),
        ("drop_forbidden", "RULER_OUTPUT_INVALID", False),
        ("drop_must_not", "RULER_OUTPUT_INVALID", False),
    ],
)
def test_ruler_failures_stop_before_judgment(planning_env, mode, code, retryable):
    root, index_root = planning_env
    executor = DeterministicPlanningExecutor(ruler_mode=mode)
    with pytest.raises(PlanningPipelineError) as error:
        _run(root, index_root, executor)
    assert error.value.code == code
    assert error.value.retryable is retryable
    assert executor.calls == ["ruler"]
    assert not planning_current_task_root(root, STORY).exists()


@pytest.mark.parametrize(
    ("mode", "code"),
    [
        ("malformed", "JUDGMENT_OUTPUT_INVALID"),
        ("missing_node_coverage", "JUDGMENT_NODE_COVERAGE_INCOMPLETE"),
        ("average", "JUDGMENT_AVERAGE_WEIGHTING"),
    ],
)
def test_judgment_failures_never_run_generator_or_write_runtime(planning_env, mode, code):
    root, index_root = planning_env
    executor = DeterministicPlanningExecutor(judgment_mode=mode)
    with pytest.raises(PlanningPipelineError) as error:
        _run(root, index_root, executor, write_runtime=True)
    assert error.value.code == code
    assert executor.calls == ["ruler", "judgment"]
    assert not planning_current_task_root(root, STORY).exists()


def test_missing_required_outline_levels_and_explicit_scene_are_structured(tmp_path):
    index_root = initialize_planning_library(tmp_path)
    import_planning_outlines(tmp_path, index_root, include_series=False, include_volume=False)
    with pytest.raises(PlanningPipelineError) as missing:
        run_planning_pipeline(tmp_path, index_root, request(), executor=DeterministicPlanningExecutor())
    assert missing.value.code == "OUTLINE_STACK_NOT_FOUND"
    assert set(missing.value.details["missing_levels"]) == {"series", "volume"}

    second = tmp_path / "second"
    index_second = initialize_planning_library(second)
    import_planning_outlines(second, index_second)
    with pytest.raises(PlanningPipelineError) as scene_missing:
        run_planning_pipeline(second, index_second, request(scene=2), executor=DeterministicPlanningExecutor())
    assert scene_missing.value.code == "OUTLINE_STACK_NOT_FOUND"


def test_hard_outline_conflict_stops_before_ruler(planning_env):
    root, index_root = planning_env
    series_path = root / f"stories/{STORY}/outline/series/main.yaml"
    chapter_path = root / f"stories/{STORY}/outline/chapters/volume-04/chapter-018.yaml"
    series = yaml.safe_load(series_path.read_text(encoding="utf-8"))
    chapter = yaml.safe_load(chapter_path.read_text(encoding="utf-8"))
    series["outline"]["must_not_happen"] = [{"constraint_id": "conflict-no", "content": "主角离队"}]
    chapter["outline"]["must_happen"] = [{"constraint_id": "conflict-yes", "content": "主角离队"}]
    series_path.write_text(yaml.safe_dump(series, allow_unicode=True, sort_keys=False), encoding="utf-8")
    chapter_path.write_text(yaml.safe_dump(chapter, allow_unicode=True, sort_keys=False), encoding="utf-8")
    rebuild_fixture_indexes(root, index_root)
    executor = DeterministicPlanningExecutor()
    with pytest.raises(PlanningPipelineError) as error:
        run_planning_pipeline(root, index_root, request(), executor=executor)
    assert error.value.code == "OUTLINE_RESOLVE_CONFLICT"
    assert executor.calls == []


def test_cross_story_isolation_for_outline_modules_and_context(tmp_path):
    other = "outline-pipeline-other"
    index_root = initialize_planning_library(tmp_path, stories=(STORY, other))
    import_planning_outlines(tmp_path, index_root, story_id=STORY)
    import_planning_outlines(tmp_path, index_root, story_id=other)
    left = run_planning_pipeline(tmp_path, index_root, request(STORY), executor=DeterministicPlanningExecutor())["planning_result"]
    right = run_planning_pipeline(tmp_path, index_root, request(other), executor=DeterministicPlanningExecutor())["planning_result"]
    assert left["task_identity"]["story_id"] == STORY
    assert right["task_identity"]["story_id"] == other
    assert all(row["story_id"] == STORY for row in left["retrieved_context"]["source_index"])
    assert all(row["story_id"] == other for row in right["retrieved_context"]["source_index"])
    assert other not in yaml.safe_dump(left, allow_unicode=True)


def test_inspect_and_dry_run_call_no_executor_write_no_runtime_or_database(planning_env):
    root, index_root = planning_env
    database = index_root / f"stories/{STORY}.db"
    before = (database.stat().st_mtime_ns, hashlib.sha256(database.read_bytes()).hexdigest())
    inspection = inspect_planning_pipeline(root, index_root, request())["planning_inspection"]
    executor = DeterministicPlanningExecutor()
    dry = run_planning_pipeline(root, index_root, request(), executor=executor, write_runtime=True, dry_run=True)
    after = (database.stat().st_mtime_ns, hashlib.sha256(database.read_bytes()).hexdigest())
    assert inspection["model_called"] is False and inspection["runtime_written"] is False
    assert dry["planning_dry_run"]["model_called"] is False
    assert executor.calls == []
    assert before == after
    assert not planning_current_task_root(root, STORY).exists()


def test_runtime_is_atomic_repeatable_validatable_and_not_indexed(planning_env):
    root, index_root = planning_env
    first = _run(root, index_root, write_runtime=True)
    runtime = Path(first["runtime_path"])
    assert sorted(path.name for path in runtime.iterdir()) == sorted(PLANNING_ARTIFACT_FILES)
    validation = validate_planning_runtime(root, index_root, story_id=STORY)["planning_runtime_validation"]
    assert validation["valid"] is True and validation["generator_executed"] is False
    second = _run(root, index_root, write_runtime=True)
    assert Path(second["runtime_path"]) == runtime
    completed = root / f"stories/{STORY}/runtime/completed"
    assert any(path.is_dir() for path in completed.iterdir())
    rows = SqliteIndex(index_root / f"stories/{STORY}.db").filter_documents(
        STORY, "main", document_type="runtime_artifact", statuses=["runtime"]
    )
    assert rows == []


def test_formal_material_and_databases_are_unchanged_by_successful_run(planning_env):
    root, index_root = planning_env
    before = snapshot_persistent_state(root, index_root, STORY)
    _run(root, index_root, write_runtime=True)
    after = snapshot_persistent_state(root, index_root, STORY)
    assert before.digest == after.digest
    assert before.files == after.files
    assert before.databases == after.databases


def test_real_cli_inspect_dry_run_validate_and_no_fake_default(planning_env):
    root, index_root = planning_env
    _run(root, index_root, write_runtime=True)
    base = [
        sys.executable, "-m", "novel_rag.cli", "--library", str(root), "--index", str(index_root),
    ]
    identity = ["--story-id", STORY, "--timeline-id", "main", "--volume", "4", "--chapter", "18"]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path(__file__).parents[1])
    options = dict(cwd=Path(__file__).parents[1], env=env, capture_output=True, text=True, encoding="utf-8")
    inspect = subprocess.run([*base, "planning", "inspect", *identity], **options)
    dry = subprocess.run([*base, "planning", "run", *identity, "--dry-run"], **options)
    real = subprocess.run([*base, "planning", "run", *identity], **options)
    validate = subprocess.run([*base, "planning", "validate", "--story-id", STORY], **options)
    assert inspect.returncode == 0 and "model_called: false" in inspect.stdout
    assert dry.returncode == 0 and "runtime_written: false" in dry.stdout
    assert real.returncode == 1 and "RULER_EXECUTION_FAILED" in real.stdout
    assert "deterministic-planning-test" not in real.stdout
    assert validate.returncode == 0 and "STOP_BEFORE_GENERATOR" in validate.stdout


def test_fixture_library_has_no_validation_issues(planning_env):
    root, _ = planning_env
    documents, issues = load_valid_documents(root)
    assert not issues
    assert len([doc for doc in documents if doc.metadata.get("document_type") == "outline"]) == 3
