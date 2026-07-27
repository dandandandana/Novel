from __future__ import annotations

import copy

import pytest

from novel_rag.generator import (
    GeneratorPipelineError,
    _stable_hash,
    run_skeleton_stage,
    validate_skeleton,
)
from novel_rag.generator_coverage import coverage_contract_payload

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
