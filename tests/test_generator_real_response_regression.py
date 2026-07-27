from __future__ import annotations

import json
from pathlib import Path

import copy

from novel_rag.generator import run_generator_skeleton_pipeline
from novel_rag.generator_coverage import canonicalize_draft_coverage

from .generator_support import (
    DeterministicGeneratorExecutor,
    build_generator_fixture_context,
    initialize_generator_library,
    prepare_generator_runtime,
)


FIXTURE = Path(__file__).parent / "fixtures" / "generator-real-skeleton-missing-nodes.json"


def test_sanitized_real_failure_stays_missing_and_is_not_fabricated(tmp_path):
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    _, _, _, _, wrapper = build_generator_fixture_context(tmp_path)
    generator_input = wrapper["generator_input"]
    output = fixture["skeleton_output"]
    result = canonicalize_draft_coverage(
        output["draft_coverage"],
        generation_plan=generator_input["generation_plan"],
        draft_text=output["content"],
        stage="skeleton",
        task_identity=generator_input["metadata"],
        generation_plan_id=generator_input["provenance"]["generation_plan_id"],
        generation_plan_sha256=generator_input["validation_evidence"]["generation_plan_sha256"],
    )
    assert fixture["fixture_metadata"]["source_response_sha256"]
    assert "nodes" not in result.coverage
    assert result.coverage["legacy_list"] == output["draft_coverage"]
    assert any(issue.code == "GENERATOR_COVERAGE_NODES_MISSING" for issue in result.issues)


def test_sanitized_real_failure_shape_triggers_one_real_boundary_repair(tmp_path):
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))

    class RegressionExecutor(DeterministicGeneratorExecutor):
        def run(self, stage, system_spec, payload, output_schema):
            result = super().run(stage, system_spec, payload, output_schema)
            if stage == "generator_skeleton":
                result = copy.deepcopy(result)
                result["skeleton_output"]["draft_coverage"] = copy.deepcopy(
                    fixture["skeleton_output"]["draft_coverage"]
                )
            return result

    index = initialize_generator_library(tmp_path)
    prepare_generator_runtime(tmp_path)
    executor = RegressionExecutor(supports_coverage_repair=True)
    result = run_generator_skeleton_pipeline(
        tmp_path,
        index,
        story_id="outline-pipeline-fixture",
        executor=executor,
        write_runtime=True,
    )
    assert executor.calls == ["generator_skeleton", "generator_skeleton_coverage_repair"]
    assert result["generator_skeleton_result"]["coverage_repair"]["applied"] is True
