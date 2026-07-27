from __future__ import annotations

import copy

import pytest

from novel_rag.generator import GeneratorPipelineError, validate_generator_input

from .generator_support import build_generator_fixture_context


def _valid(tmp_path):
    _, handoff, _, _, wrapper = build_generator_fixture_context(tmp_path)
    return handoff, wrapper["generator_input"]


@pytest.mark.parametrize("missing", ["execution_contract", "generation_plan", "writing_context"])
def test_required_planning_handoff_sections_cannot_be_missing(tmp_path, missing):
    handoff, value = _valid(tmp_path)
    value = copy.deepcopy(value)
    value.pop(missing)
    with pytest.raises(GeneratorPipelineError) as caught:
        validate_generator_input(value, handoff=handoff)
    assert caught.value.code == "GENERATOR_INPUT_INVALID"


def test_identity_mismatch_is_rejected(tmp_path):
    handoff, value = _valid(tmp_path)
    value = copy.deepcopy(value)
    value["metadata"]["chapter"] += 1
    with pytest.raises(GeneratorPipelineError) as caught:
        validate_generator_input(value, handoff=handoff)
    assert caught.value.code == "GENERATOR_IDENTITY_MISMATCH"


def test_invalid_planning_status_is_rejected(tmp_path):
    handoff, value = _valid(tmp_path)
    value = copy.deepcopy(value)
    value["validation_evidence"]["planning_status"] = "failed"
    with pytest.raises(GeneratorPipelineError) as caught:
        validate_generator_input(value, handoff=handoff)
    assert caught.value.code == "GENERATOR_INPUT_INVALID"


def test_raw_outline_bypass_is_rejected(tmp_path):
    handoff, value = _valid(tmp_path)
    value = copy.deepcopy(value)
    value["outline_stack"] = {"raw": "not allowed"}
    with pytest.raises(GeneratorPipelineError) as caught:
        validate_generator_input(value, handoff=handoff)
    assert caught.value.code == "GENERATOR_INPUT_INVALID"


def test_deprecated_generator_spec_in_input_is_rejected(tmp_path):
    handoff, value = _valid(tmp_path)
    value = copy.deepcopy(value)
    value["active_generator_specs"][0]["metadata"]["status"] = "deprecated"
    with pytest.raises(GeneratorPipelineError) as caught:
        validate_generator_input(value, handoff=handoff)
    assert caught.value.code == "GENERATOR_INPUT_INVALID"


def test_provenance_is_complete_and_bound_to_planning(tmp_path):
    handoff, value = _valid(tmp_path)
    report = validate_generator_input(value, handoff=handoff)
    assert report["valid"] is True
    assert report["execution_contract_id"].startswith("execution-contract-")
    assert report["generation_plan_id"].startswith("generation-plan-")
    assert value["provenance"]["raw_outline_supplied"] is False
    assert value["provenance"]["full_history_supplied"] is False


def test_provenance_cannot_claim_full_history_input(tmp_path):
    handoff, value = _valid(tmp_path)
    value = copy.deepcopy(value)
    value["provenance"]["full_history_supplied"] = True
    with pytest.raises(GeneratorPipelineError) as caught:
        validate_generator_input(value, handoff=handoff)
    assert caught.value.code == "GENERATOR_INPUT_INVALID"
