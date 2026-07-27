from __future__ import annotations

import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
TEMP_PARENT = ROOT / ".planning-pipeline-temp"
PRODUCTION_LIBRARY = ROOT / "novel-rag"
PRODUCTION_STORY = "overturned-world-fujimaru"
sys.path.insert(0, str(ROOT))

from novel_rag.planning import (  # noqa: E402
    PlanningPipelineError,
    build_planning_request,
    inspect_planning_pipeline,
    run_planning_pipeline,
    snapshot_persistent_state,
    validate_planning_runtime,
)
from tests.planning_support import (  # noqa: E402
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


def run_cli(library: Path, index_root: Path, *args: str, expected: int = 0) -> dict:
    completed = subprocess.run(
        [sys.executable, "-m", "novel_rag.cli", "--library", str(library), "--index", str(index_root), *args],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT), "TEMP": str(TEMP_PARENT), "TMP": str(TEMP_PARENT)},
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if completed.returncode != expected:
        raise AssertionError(f"CLI exit={completed.returncode}, expected={expected}\n{completed.stdout}\n{completed.stderr}")
    return yaml.safe_load(completed.stdout) or {}


def expect_error(root: Path, index_root: Path, executor: DeterministicPlanningExecutor, code: str) -> PlanningPipelineError:
    try:
        run_planning_pipeline(root, index_root, request(), executor=executor, write_runtime=True)
    except PlanningPipelineError as exc:
        if exc.code != code:
            raise AssertionError(f"expected {code}, got {exc.code}") from exc
        return exc
    raise AssertionError(f"expected {code}")


def make_conflict(root: Path, index_root: Path) -> None:
    series_path = root / f"stories/{STORY}/outline/series/main.yaml"
    chapter_path = root / f"stories/{STORY}/outline/chapters/volume-04/chapter-018.yaml"
    series = yaml.safe_load(series_path.read_text(encoding="utf-8"))
    chapter = yaml.safe_load(chapter_path.read_text(encoding="utf-8"))
    series["outline"]["must_not_happen"].append({"constraint_id": "verify-conflict-no", "content": "主角离队"})
    chapter["outline"]["must_happen"] = [{"constraint_id": "verify-conflict-yes", "content": "主角离队"}]
    series_path.write_text(yaml.safe_dump(series, allow_unicode=True, sort_keys=False), encoding="utf-8")
    chapter_path.write_text(yaml.safe_dump(chapter, allow_unicode=True, sort_keys=False), encoding="utf-8")
    rebuild_fixture_indexes(root, index_root)


def main() -> None:
    TEMP_PARENT.mkdir(parents=True, exist_ok=True)
    production_before = snapshot_persistent_state(PRODUCTION_LIBRARY, PRODUCTION_LIBRARY / "index", PRODUCTION_STORY)
    with tempfile.TemporaryDirectory(prefix="planning-acceptance-", dir=TEMP_PARENT) as temp_name:
        library = Path(temp_name) / "novel-rag"
        index_root = initialize_planning_library(library)
        import_planning_outlines(library, index_root)
        retrieval_case = {
            "tests": [{
                "id": "planning-exact-stack-and-context",
                "story_id": STORY,
                "timeline_id": "main",
                "planning_context": {"volume": 4, "chapter": 18},
                "expected_outline_levels": ["series", "volume", "chapter"],
                "expected_constraint_ids": [SERIES_MARKER, VOLUME_MARKER],
                "expected_chapter_node_count": 10,
                "expected_document_ids": [],
                "forbidden_statuses": ["draft", "deprecated", "archived", "runtime"],
            }]
        }
        (library / f"stories/{STORY}/retrieval-tests.yaml").write_text(
            yaml.safe_dump(retrieval_case, allow_unicode=True, sort_keys=False), encoding="utf-8"
        )
        retrieval_completed = subprocess.run(
            [sys.executable, str(ROOT / "scripts/run_retrieval_tests.py"), "--library", str(library), "--index", str(index_root)],
            cwd=ROOT,
            env={**os.environ, "PYTHONPATH": str(ROOT)},
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if retrieval_completed.returncode != 0 or "retrieval_cases=1 failures=0" not in retrieval_completed.stdout:
            raise AssertionError(retrieval_completed.stdout + retrieval_completed.stderr)
        print("planning_retrieval_runner=PASS exact_stack_context")
        protected_before = snapshot_persistent_state(library, index_root, STORY)
        executor = DeterministicPlanningExecutor()
        result = run_planning_pipeline(
            library, index_root, request(), executor=executor, write_runtime=True
        )["planning_result"]
        source_nodes = [
            node for node in result["resolved_outline_contract"]["outline_nodes"] if node["scope"] == "chapter"
        ]
        plan_nodes = {
            node["source_event_id"]: node
            for scene in result["generation_plan"]["scenes"] for node in scene["nodes"]
        }
        coverage = result["generation_plan"]["outline_coverage"]

        assert [row["outline_level"] for row in result["outline_stack"]["sources"]] == ["series", "volume", "chapter"]
        assert result["generation_plan"]["scenes"] and not list((library / f"stories/{STORY}/outline/scenes").rglob("*.yaml"))
        print("scenario_01=PASS three_level_stack_no_scene")

        inherited = set(result["execution_contract"]["outline_binding"]["inherited_constraint_ids"])
        assert SERIES_MARKER in inherited and SERIES_MARKER in yaml.safe_dump(result["ruler_input"], allow_unicode=True)
        print("scenario_02=PASS series_marker_trace")
        assert VOLUME_MARKER in inherited and VOLUME_MARKER in yaml.safe_dump(result["ruler_input"], allow_unicode=True)
        print("scenario_03=PASS volume_marker_trace")

        assert coverage["expected_node_count"] == coverage["covered_node_count"] == 10
        assert len({row["outline_node_id"] for row in coverage["nodes"]}) == 10
        print("scenario_04=PASS ten_node_coverage")

        validation = result["validation"]["generation_plan"]
        assert validation["no_average"] and len(validation["importance_levels"]) > 1 and len(validation["relative_weights"]) > 1
        print("scenario_05=PASS non_average_budget")

        node8 = plan_nodes[source_nodes[7]["node_id"]]
        assert node8["importance"] in {"S", "A"} and node8["treatment"] == "expand"
        print("scenario_06=PASS relationship_core")
        node7 = plan_nodes[source_nodes[6]["node_id"]]
        assert node7["importance"] != "C" and node7["information_release"]
        print("scenario_07=PASS information_release")
        assert any(node["treatment"] in {"merge", "compress"} for node in plan_nodes.values())
        print("scenario_08=PASS merge_and_compress")

        bad_ruler = DeterministicPlanningExecutor(ruler_mode="malformed")
        expect_error(library, index_root, bad_ruler, "RULER_OUTPUT_INVALID")
        assert bad_ruler.calls == ["ruler"]
        print("scenario_09=PASS invalid_ruler_stops_judgment")
        bad_judgment = DeterministicPlanningExecutor(judgment_mode="malformed")
        expect_error(library, index_root, bad_judgment, "JUDGMENT_OUTPUT_INVALID")
        assert bad_judgment.calls == ["ruler", "judgment"]
        print("scenario_10=PASS invalid_judgment_stops_generator")

        conflict_root = Path(temp_name) / "conflict-rag"
        conflict_index = initialize_planning_library(conflict_root)
        import_planning_outlines(conflict_root, conflict_index)
        make_conflict(conflict_root, conflict_index)
        conflict_executor = DeterministicPlanningExecutor()
        expect_error(conflict_root, conflict_index, conflict_executor, "OUTLINE_RESOLVE_CONFLICT")
        assert conflict_executor.calls == []
        print("scenario_11=PASS hard_conflict_stops_ruler")

        isolation_root = Path(temp_name) / "isolation-rag"
        other = "outline-pipeline-other"
        isolation_index = initialize_planning_library(isolation_root, stories=(STORY, other))
        import_planning_outlines(isolation_root, isolation_index, story_id=STORY)
        import_planning_outlines(isolation_root, isolation_index, story_id=other)
        left = run_planning_pipeline(isolation_root, isolation_index, request(STORY), executor=DeterministicPlanningExecutor())["planning_result"]
        right = run_planning_pipeline(isolation_root, isolation_index, request(other), executor=DeterministicPlanningExecutor())["planning_result"]
        assert other not in yaml.safe_dump(left, allow_unicode=True)
        assert STORY not in json.dumps(right["retrieved_context"], ensure_ascii=False)
        print("scenario_12=PASS cross_story_timeline_isolation")

        database = index_root / f"stories/{STORY}.db"
        db_before = (database.stat().st_mtime_ns, hashlib.sha256(database.read_bytes()).hexdigest())
        runtime_before = sorted(str(path.relative_to(library)) for path in (library / f"stories/{STORY}/runtime").rglob("*"))
        dry_executor = DeterministicPlanningExecutor()
        dry = run_planning_pipeline(library, index_root, request(), executor=dry_executor, write_runtime=True, dry_run=True)
        db_after = (database.stat().st_mtime_ns, hashlib.sha256(database.read_bytes()).hexdigest())
        runtime_after = sorted(str(path.relative_to(library)) for path in (library / f"stories/{STORY}/runtime").rglob("*"))
        assert dry["planning_dry_run"]["model_called"] is False and dry_executor.calls == [] and db_before == db_after and runtime_before == runtime_after
        print("scenario_13=PASS dry_run_zero_call_zero_write")

        protected_after = snapshot_persistent_state(library, index_root, STORY)
        assert protected_before.digest == protected_after.digest
        assert validate_planning_runtime(library, index_root, story_id=STORY)["planning_runtime_validation"]["valid"]
        print("scenario_14=PASS protected_material_manifest")

        identity = ["--story-id", STORY, "--timeline-id", "main", "--volume", "4", "--chapter", "18"]
        assert run_cli(library, index_root, "planning", "inspect", *identity)["planning_inspection"]["model_called"] is False
        assert run_cli(library, index_root, "planning", "run", *identity, "--dry-run")["planning_dry_run"]["runtime_written"] is False
        assert run_cli(library, index_root, "planning", "validate", "--story-id", STORY)["planning_runtime_validation"]["valid"]
        real_failure = run_cli(library, index_root, "planning", "run", *identity, expected=1)
        assert real_failure["planning_error"]["code"] == "RULER_EXECUTION_FAILED"
        print("cli_smoke=PASS inspect_run_validate no_fake_default")

    production_catalog = yaml.safe_load((PRODUCTION_LIBRARY / "registry/stories.yaml").read_text(encoding="utf-8"))["stories"]
    row = next(item for item in production_catalog if item["story_id"] == PRODUCTION_STORY)
    next_chapter = int(row["current_chapter"]) + 1
    production_request = build_planning_request(
        story_id=PRODUCTION_STORY,
        timeline_id=str(row.get("primary_timeline", "main")),
        volume=int(row["current_volume"]),
        chapter=next_chapter,
    )
    blocker = ""
    try:
        inspect_planning_pipeline(PRODUCTION_LIBRARY, PRODUCTION_LIBRARY / "index", production_request)
    except PlanningPipelineError as exc:
        assert exc.code == "OUTLINE_STACK_NOT_FOUND"
        blocker = "missing_series_volume_chapter_outline"
    assert blocker
    production_after = snapshot_persistent_state(PRODUCTION_LIBRARY, PRODUCTION_LIBRARY / "index", PRODUCTION_STORY)
    assert production_before.digest == production_after.digest
    print(f"scenario_15=BLOCKED real_execution blocker={blocker}+no_real_stage_executor production_coordinate=4/{next_chapter}")


if __name__ == "__main__":
    main()
