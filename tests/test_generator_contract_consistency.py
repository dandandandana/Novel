from __future__ import annotations

from novel_rag.generator import _stage_output_schema
from novel_rag.generator_coverage import (
    COVERAGE_CONTRACT_VERSION,
    NODE_REQUIRED_FIELDS,
    ROOT_REQUIRED_FIELDS,
    coverage_contract_facts,
    coverage_contract_payload,
    draft_coverage_schema,
    stable_json_hash,
)

from .generator_support import build_generator_fixture_context


def test_prompt_schema_validator_and_generator_input_share_one_contract(tmp_path):
    _, _, _, _, wrapper = build_generator_fixture_context(tmp_path)
    facts = coverage_contract_facts()
    schema = draft_coverage_schema()
    input_contract = wrapper["generator_input"]["draft_coverage_contract"]
    assert facts["contract_version"] == COVERAGE_CONTRACT_VERSION
    assert facts["required_root_fields"] == list(ROOT_REQUIRED_FIELDS) == schema["required"]
    assert facts["required_node_fields"] == list(NODE_REQUIRED_FIELDS) == schema["properties"]["nodes"]["items"]["required"]
    assert input_contract["facts"] == facts
    for stage in ("skeleton", "rendering"):
        stage_schema = _stage_output_schema(f"{stage}_output", stage)
        assert stage_schema["coverage_contract_version"] == COVERAGE_CONTRACT_VERSION
        required = list(ROOT_REQUIRED_FIELDS) + (["inherited_from_skeleton"] if stage == "rendering" else [])
        assert stage_schema["properties"][f"{stage}_output"]["properties"]["draft_coverage"]["required"] == required


def test_rendering_contract_names_exact_skeleton_coverage_hash(tmp_path):
    _, _, _, _, wrapper = build_generator_fixture_context(tmp_path)
    skeleton_coverage = {"contract_version": COVERAGE_CONTRACT_VERSION, "nodes": []}
    contract = coverage_contract_payload(
        wrapper["generator_input"],
        stage="rendering",
        skeleton_coverage=skeleton_coverage,
    )
    assert contract["expected_stage_root"]["inherited_from_skeleton"] == stable_json_hash(skeleton_coverage)
    assert "inherited_from_skeleton" in contract["schema"]["required"]
