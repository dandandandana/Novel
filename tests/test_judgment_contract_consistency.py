from __future__ import annotations

from pathlib import Path

import yaml

from novel_rag.codex_executor import _stage_contract
from novel_rag.judgment_contract import (
    ALLOWED_NODE_FIELDS,
    CANONICAL_PROVENANCE_PATH,
    DISPOSITION_ENUM,
    FORBIDDEN_NODE_PROVENANCE_PATH,
    JUDGMENT_CONTRACT_VERSION,
    PROVENANCE_FIELD,
    REQUIRED_COVERAGE_FIELDS,
    REQUIRED_ROOT_FIELDS,
    TREATMENT_ENUM,
    contract_facts,
)


ROOT = Path(__file__).resolve().parents[1]


def active_spec_contract():
    value = yaml.safe_load((ROOT / "novel-rag/shared/judgment/active/global/judgment-global-v1.2.yaml").read_text(encoding="utf-8"))
    return value["judgment"]["output_contract"]


def test_active_spec_validator_and_prompt_share_contract_version_and_enums():
    spec = active_spec_contract()
    prompt = _stage_contract("judgment", {"root": "generation_plan", "required_sections": list(REQUIRED_ROOT_FIELDS)})
    assert spec["contract_version"] == JUDGMENT_CONTRACT_VERSION
    assert tuple(spec["allowed_enums"]["disposition"]) == DISPOSITION_ENUM
    assert tuple(spec["allowed_enums"]["treatment"]) == TREATMENT_ENUM
    assert JUDGMENT_CONTRACT_VERSION in prompt
    for value in (*DISPOSITION_ENUM, *TREATMENT_ENUM):
        assert value in prompt


def test_required_coverage_fields_and_root_sections_are_consistent():
    spec = active_spec_contract()
    facts = contract_facts()
    assert tuple(spec["required_sections"]) == REQUIRED_ROOT_FIELDS
    assert spec["coverage_contract"]["required_fields"] == facts["outline_coverage_shape"]["required_fields"]


def test_prompt_validator_and_transport_schema_share_nested_provenance_contract():
    facts = contract_facts()
    prompt = _stage_contract("judgment", {"root": "generation_plan", "required_sections": list(REQUIRED_ROOT_FIELDS), **facts})
    provenance = facts["provenance_contract"]
    assert provenance == {
        "field": PROVENANCE_FIELD,
        "canonical_required_path": CANONICAL_PROVENANCE_PATH,
        "forbidden_duplicate_path": FORBIDDEN_NODE_PROVENANCE_PATH,
        "single_source": True,
    }
    assert facts["allowed_node_fields"] == sorted(ALLOWED_NODE_FIELDS)
    assert PROVENANCE_FIELD not in ALLOWED_NODE_FIELDS
    assert PROVENANCE_FIELD in REQUIRED_COVERAGE_FIELDS
    assert CANONICAL_PROVENANCE_PATH in prompt
    assert FORBIDDEN_NODE_PROVENANCE_PATH in prompt
    assert "never copy provenance into a plan node" in prompt

    schema = facts["transport_schema"]["properties"]["generation_plan"]["properties"]
    node_schema = schema["scenes"]["items"]["properties"]["nodes"]["items"]
    coverage_schema = schema["outline_coverage"]["properties"]["nodes"]["items"]
    assert node_schema["additionalProperties"] is False
    assert set(node_schema["properties"]) == ALLOWED_NODE_FIELDS
    assert PROVENANCE_FIELD not in node_schema["properties"]
    assert PROVENANCE_FIELD in coverage_schema["required"]
    assert PROVENANCE_FIELD in coverage_schema["properties"]
