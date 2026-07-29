from __future__ import annotations

import copy

import pytest

from novel_rag.generator import (
    GeneratorPipelineError,
    _budget_validation,
    _stable_hash,
    run_skeleton_stage,
    validate_skeleton,
)
from novel_rag.generator_coverage import coverage_contract_payload, effective_node_budget

from .generator_support import DeterministicGeneratorExecutor, build_generator_fixture_context


def _context(tmp_path):
    _, _, modules, _, wrapper = build_generator_fixture_context(tmp_path)
    return modules, wrapper


def _output(modules, wrapper, mode="valid"):
    return run_skeleton_stage(DeterministicGeneratorExecutor(skeleton_mode=mode), modules, wrapper)


def test_skeleton_covers_every_node_and_preserves_b_merge_and_s_core(tmp_path):
    modules, wrapper = _context(tmp_path)
    output = _output(modules, wrapper)
    report = validate_skeleton(wrapper["generator_input"], output)
    rows = report["coverage"]["nodes"]
    assert report["valid"] is True
    assert len(rows) == 10
    assert all(row["status"] in {"compressed", "merged"} for row in rows if row["importance"] == "B")
    assert any(row["importance"] == "S" and row["actual_size"] > 0 for row in rows)
    merged = [row for row in rows if row["status"] == "merged"]
    assert merged


def test_c_node_must_be_omitted_and_c_return_is_rejected(tmp_path):
    modules, wrapper = _context(tmp_path)
    wrapper = copy.deepcopy(wrapper)
    node = next(
        node
        for scene in wrapper["generator_input"]["generation_plan"]["scenes"]
        for node in scene["nodes"]
        if node["node_id"] == "plan-node-06"
    )
    node.update({"importance": "C", "treatment": "omit", "merge_with": None, "relative_weight": 0})
    wrapper["generator_input"]["validation_evidence"]["generation_plan_sha256"] = _stable_hash(wrapper["generator_input"]["generation_plan"])
    wrapper["generator_input"]["draft_coverage_contract"] = coverage_contract_payload(wrapper["generator_input"])
    output = _output(modules, wrapper)
    report = validate_skeleton(wrapper["generator_input"], output)
    report_row = next(row for row in report["coverage"]["nodes"] if row["plan_node_id"] == "plan-node-06")
    assert report_row["status"] == "omitted"
    output_row = next(row for row in output["draft_coverage"]["nodes"] if row["plan_node_id"] == "plan-node-06")
    output_row.update({
        "status": "covered", "output_spans": [{"start": 0, "end": 5}], "actual_size": 5,
    })
    with pytest.raises(GeneratorPipelineError) as caught:
        validate_skeleton(wrapper["generator_input"], output)
    assert caught.value.code == "GENERATOR_C_NODE_RETURNED"


@pytest.mark.parametrize(
    ("mode", "code"),
    [
        ("missing_coverage", "GENERATOR_NODE_COVERAGE_INCOMPLETE"),
        ("b_expanded", "GENERATOR_B_NODE_EXPANDED"),
        ("average", "GENERATOR_AVERAGE_WEIGHTING"),
        ("forbidden_reveal", "GENERATOR_FORBIDDEN_REVEAL"),
        ("new_setting", "GENERATOR_UNAUTHORIZED_SETTING"),
        ("relationship_change", "GENERATOR_UNAUTHORIZED_SETTING"),
        ("split_merged", "GENERATOR_NODE_COVERAGE_INCOMPLETE"),
    ],
)
def test_skeleton_structural_violations_are_detected(tmp_path, mode, code):
    modules, wrapper = _context(tmp_path)
    output = _output(modules, wrapper, mode)
    with pytest.raises(GeneratorPipelineError) as caught:
        validate_skeleton(wrapper["generator_input"], output)
    assert caught.value.code == code


def test_skeleton_requires_all_must_happen_declarations(tmp_path):
    modules, wrapper = _context(tmp_path)
    wrapper = copy.deepcopy(wrapper)
    wrapper["generator_input"]["execution_contract"]["must_happen"] = [
        {"constraint_id": "fixture-must-happen", "content": "fixture required event"}
    ]
    wrapper["generator_input"]["validation_evidence"]["execution_contract_sha256"] = _stable_hash(
        wrapper["generator_input"]["execution_contract"]
    )
    output = _output(modules, wrapper)
    output["declarations"]["must_happen_ids"].pop()
    with pytest.raises(GeneratorPipelineError) as caught:
        validate_skeleton(wrapper["generator_input"], output)
    assert caught.value.code == "GENERATOR_NODE_COVERAGE_INCOMPLETE"


def test_skeleton_executor_malformed_output_fails_without_repair(tmp_path):
    modules, wrapper = _context(tmp_path)
    with pytest.raises(GeneratorPipelineError) as caught:
        _output(modules, wrapper, "malformed")
    assert caught.value.code == "GENERATOR_SKELETON_INVALID"


@pytest.mark.parametrize("actual_size", [91, 98])
def test_compression_examples_over_effective_85_percent_are_rejected(actual_size):
    node = {
        "node_id": "compress-node",
        "source_event_id": "compress-node",
        "importance": "B",
        "treatment": "compress",
        "relative_weight": 1,
    }
    generator_input = {
        "metadata": {"target_length": 104},
        "generation_plan": {
            "global_budget": {"target_length": 104},
            "scenes": [{"scene_id": "scene", "nodes": [node]}],
        },
    }
    coverage = {"nodes": [{"plan_node_id": "compress-node", "actual_size": actual_size}]}
    report, errors, codes = _budget_validation(generator_input, coverage, stage="skeleton")
    assert effective_node_budget(104, "compress")["effective_max_chars"] == 88
    assert report["by_node"][0]["effective_max_chars"] == 88
    assert report["by_node"][0]["status"] == "compressed_node_expanded"
    assert errors == ["compress-node: merge/compress node exceeds its budget"]
    assert codes["compress-node"] == "GENERATOR_BUDGET_VIOLATION"


def test_compression_effective_floor_boundary_is_accepted():
    node = {
        "node_id": "compress-node",
        "source_event_id": "compress-node",
        "importance": "B",
        "treatment": "merge",
        "relative_weight": 1,
    }
    generator_input = {
        "metadata": {"target_length": 104},
        "generation_plan": {
            "global_budget": {"target_length": 104},
            "scenes": [{"scene_id": "scene", "nodes": [node]}],
        },
    }
    coverage = {"nodes": [{"plan_node_id": "compress-node", "actual_size": 88}]}
    report, errors, codes = _budget_validation(generator_input, coverage, stage="skeleton")
    assert report["by_node"][0]["effective_max_chars"] == 88
    assert report["by_node"][0]["status"] == "within_budget"
    assert errors == []
    assert codes == {}
