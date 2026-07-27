from __future__ import annotations

import copy

import pytest

from novel_rag.generator import (
    GeneratorPipelineError,
    _stable_hash,
    run_rendering_stage,
    run_skeleton_stage,
    validate_rendering,
    validate_skeleton,
)
from novel_rag.generator_coverage import coverage_contract_payload

from .generator_support import DeterministicGeneratorExecutor, build_generator_fixture_context


def _context(tmp_path):
    _, _, modules, _, wrapper = build_generator_fixture_context(tmp_path)
    skeleton_executor = DeterministicGeneratorExecutor()
    skeleton = run_skeleton_stage(skeleton_executor, modules, wrapper)
    skeleton_validation = validate_skeleton(wrapper["generator_input"], skeleton)
    return modules, wrapper, skeleton, skeleton_validation


def _render(modules, wrapper, skeleton, skeleton_validation, mode="valid"):
    executor = DeterministicGeneratorExecutor(rendering_mode=mode)
    output = run_rendering_stage(executor, modules, wrapper, skeleton, skeleton_validation)
    return output, executor


def test_rendering_only_strengthens_s_and_authorized_a(tmp_path):
    modules, wrapper, skeleton, skeleton_validation = _context(tmp_path)
    rendered, _ = _render(modules, wrapper, skeleton, skeleton_validation)
    report = validate_rendering(wrapper["generator_input"], skeleton, skeleton_validation, rendered)
    before = {row["plan_node_id"]: row["actual_size"] for row in skeleton_validation["coverage"]["nodes"]}
    after = {row["plan_node_id"]: row["actual_size"] for row in report["coverage"]["nodes"]}
    assert after["plan-node-08"] > before["plan-node-08"]
    assert after["plan-node-07"] > before["plan-node-07"]
    assert after["plan-node-03"] == before["plan-node-03"]
    assert all(after[node_id] == before[node_id] for node_id in before if node_id in {"plan-node-01", "plan-node-02", "plan-node-06", "plan-node-09", "plan-node-10"})
    assert report["stop_reason"] == "STOP_BEFORE_AUDIT"


@pytest.mark.parametrize(
    ("mode", "code"),
    [
        ("unauthorized_a", "GENERATOR_UNAUTHORIZED_A_ENHANCEMENT"),
        ("b_expanded", "GENERATOR_B_NODE_EXPANDED"),
        ("new_setting", "GENERATOR_UNAUTHORIZED_SETTING"),
        ("relationship_change", "GENERATOR_UNAUTHORIZED_SETTING"),
        ("new_symbol", "GENERATOR_UNAUTHORIZED_SETTING"),
        ("new_memory", "GENERATOR_UNAUTHORIZED_SETTING"),
        ("reorder", "GENERATOR_NODE_COVERAGE_INCOMPLETE"),
        ("split_merged", "GENERATOR_NODE_COVERAGE_INCOMPLETE"),
    ],
)
def test_rendering_violations_are_detected(tmp_path, mode, code):
    modules, wrapper, skeleton, skeleton_validation = _context(tmp_path)
    rendered, _ = _render(modules, wrapper, skeleton, skeleton_validation, mode)
    with pytest.raises(GeneratorPipelineError) as caught:
        validate_rendering(wrapper["generator_input"], skeleton, skeleton_validation, rendered)
    assert caught.value.code == code


def test_rendering_cannot_change_factual_events(tmp_path):
    modules, wrapper, skeleton, skeleton_validation = _context(tmp_path)
    rendered, _ = _render(modules, wrapper, skeleton, skeleton_validation)
    rendered["factual_events"][0]["event"] = "changed fact"
    with pytest.raises(GeneratorPipelineError) as caught:
        validate_rendering(wrapper["generator_input"], skeleton, skeleton_validation, rendered)
    assert caught.value.code == "GENERATOR_RENDERING_INVALID"


def test_rendering_c_node_cannot_return(tmp_path):
    modules, wrapper, _, _ = _context(tmp_path)
    wrapper = copy.deepcopy(wrapper)
    node = next(
        node for scene in wrapper["generator_input"]["generation_plan"]["scenes"]
        for node in scene["nodes"] if node["node_id"] == "plan-node-06"
    )
    node.update({"importance": "C", "treatment": "omit", "merge_with": None, "relative_weight": 0})
    wrapper["generator_input"]["validation_evidence"]["generation_plan_sha256"] = _stable_hash(wrapper["generator_input"]["generation_plan"])
    wrapper["generator_input"]["draft_coverage_contract"] = coverage_contract_payload(wrapper["generator_input"])
    skeleton = run_skeleton_stage(DeterministicGeneratorExecutor(), modules, wrapper)
    skeleton_validation = validate_skeleton(wrapper["generator_input"], skeleton)
    rendered, _ = _render(modules, wrapper, skeleton, skeleton_validation)
    row = next(row for row in rendered["draft_coverage"]["nodes"] if row["plan_node_id"] == "plan-node-06")
    row.update({"status": "covered", "output_spans": [{"start": 0, "end": 5}], "actual_size": 5})
    with pytest.raises(GeneratorPipelineError) as caught:
        validate_rendering(wrapper["generator_input"], skeleton, skeleton_validation, rendered)
    assert caught.value.code == "GENERATOR_C_NODE_RETURNED"


def test_rendering_requires_passed_skeleton_validation_before_executor_call(tmp_path):
    modules, wrapper, skeleton, skeleton_validation = _context(tmp_path)
    executor = DeterministicGeneratorExecutor()
    invalid = copy.deepcopy(skeleton_validation)
    invalid["valid"] = False
    with pytest.raises(GeneratorPipelineError) as caught:
        run_rendering_stage(executor, modules, wrapper, skeleton, invalid)
    assert caught.value.code == "GENERATOR_SKELETON_INVALID"
    assert executor.calls == []
