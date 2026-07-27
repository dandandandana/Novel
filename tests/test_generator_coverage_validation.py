from __future__ import annotations

import copy

import pytest

from novel_rag.generator import _canonicalize_stage_coverage, run_skeleton_stage
from novel_rag.generator_coverage import stable_json_hash, validate_draft_coverage

from .generator_support import DeterministicGeneratorExecutor, build_generator_fixture_context


@pytest.fixture()
def coverage_context(tmp_path):
    _, _, modules, _, wrapper = build_generator_fixture_context(tmp_path)
    raw = run_skeleton_stage(DeterministicGeneratorExecutor(), modules, wrapper)
    output, _ = _canonicalize_stage_coverage(wrapper["generator_input"], raw, stage="skeleton")
    return wrapper["generator_input"], output


def _validate(generator_input, output):
    return validate_draft_coverage(
        output["draft_coverage"],
        generator_input=generator_input,
        draft_text=output["content"],
        stage="skeleton",
    )


def test_valid_spans_and_merged_shared_spans_pass(coverage_context):
    generator_input, output = coverage_context
    result = _validate(generator_input, output)
    assert result["valid"] is True
    rows = {row["plan_node_id"]: row for row in output["draft_coverage"]["nodes"]}
    for node in [node for scene in generator_input["generation_plan"]["scenes"] for node in scene["nodes"] if node.get("treatment") == "merge"]:
        assert rows[node["node_id"]]["output_spans"] == rows[node["merge_with"]]["output_spans"]


@pytest.mark.parametrize("mutation", ["out_of_bounds", "empty", "reverse", "hash", "actual_size", "covered_without_span"])
def test_invalid_span_and_hash_cases_are_rejected(coverage_context, mutation):
    generator_input, output = copy.deepcopy(coverage_context)
    row = next(row for row in output["draft_coverage"]["nodes"] if row["status"] == "covered")
    if mutation == "out_of_bounds":
        row["output_spans"] = [{"start": 0, "end": len(output["content"]) + 1}]
    elif mutation == "empty":
        row["output_spans"] = [{"start": 0, "end": 0}]
    elif mutation == "reverse":
        row["output_spans"] = [{"start": 8, "end": 3}]
    elif mutation == "hash":
        output["draft_coverage"]["draft_hash"] = stable_json_hash(output["content"] + "changed")
    elif mutation == "actual_size":
        row["actual_size"] += 1
    else:
        row["output_spans"] = []
        row["actual_size"] = 0
    result = _validate(generator_input, output)
    assert result["valid"] is False
    assert result["issues"]


def test_c_or_omitted_node_may_not_claim_a_span(coverage_context):
    generator_input, output = copy.deepcopy(coverage_context)
    plan = next(node for scene in generator_input["generation_plan"]["scenes"] for node in scene["nodes"] if node["node_id"] == "plan-node-06")
    plan.update({"importance": "C", "treatment": "omit", "merge_with": None})
    row = next(row for row in output["draft_coverage"]["nodes"] if row["plan_node_id"] == "plan-node-06")
    row.update({"importance": "C", "treatment": "omit", "merge_with": None, "authorization": "omit_only", "status": "omitted"})
    result = _validate(generator_input, output)
    assert any(issue["code"] == "GENERATOR_COVERAGE_C_NODE_RETURNED" for issue in result["issues"])
