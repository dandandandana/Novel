from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from novel_rag.generator import _budget_validation
from novel_rag.generator_coverage import (
    B_PLANNED_GROWTH_RATIO,
    RENDERING_B_RELATIVE_GROWTH_RATIO,
    RENDERING_MERGE_COMPRESS_RELATIVE_GROWTH_RATIO,
    compute_rendering_node_budget,
    render_coverage_prompt_contract,
)


FIXTURE_PATH = Path(__file__).parent / "fixtures/generator-rendering-growth-real-pressure.json"


def _fixture() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def _generator_input(node: dict) -> dict:
    plan_node = {
        "node_id": node["node_id"],
        "source_event_id": node["node_id"],
        "event": "sanitized rendering-growth regression event",
        "importance": node["importance"],
        "treatment": node["treatment"],
        "merge_with": [],
        "relative_weight": 1,
    }
    return {
        "metadata": {
            "task_id": "sanitized-rendering-growth-regression",
            "story_id": "sanitized-story",
            "timeline_id": "main",
            "target_length": node["planned_chars"],
        },
        "generation_plan": {
            "global_budget": {"target_length": node["planned_chars"]},
            "scenes": [{"scene_id": "scene-01", "nodes": [plan_node]}],
        },
        "execution_contract": {"must_happen": []},
        "provenance": {
            "execution_contract_id": "execution-contract-sanitized",
            "generation_plan_id": "generation-plan-sanitized",
            "module_versions": [],
            "style_module_ids": [],
        },
        "validation_evidence": {"generation_plan_sha256": "0" * 64},
    }


def _skeleton_coverage(node: dict) -> dict:
    return {
        "nodes": [{
            "plan_node_id": node["node_id"],
            "actual_size": node["skeleton_actual_size"],
        }]
    }


def test_real_pressure_fixture_closes_authoritative_growth_budget() -> None:
    fixture = _fixture()
    node = fixture["node"]
    budget = compute_rendering_node_budget(
        importance=node["importance"],
        treatment=node["treatment"],
        planned_chars=node["planned_chars"],
        effective_max_chars=node["effective_max_chars"],
        skeleton_actual_size=node["skeleton_actual_size"],
        authorization=node["authorization"],
    )

    assert budget["planned_chars"] == 173
    assert budget["effective_max_chars"] == 147
    assert budget["skeleton_actual_size"] == 91
    assert budget["b_planned_growth_ratio"] == float(B_PLANNED_GROWTH_RATIO)
    assert budget["rendering_growth_ratio"] == float(RENDERING_B_RELATIVE_GROWTH_RATIO)
    assert budget["relative_growth_max_chars"] == 100
    assert budget["rendering_effective_max_chars"] == 100
    assert {row["policy"] for row in budget["rendering_growth_constraints"]} == {
        "b_importance",
        "merge_compress",
    }
    assert {
        row["policy"]: row["ratio"] for row in budget["rendering_growth_constraints"]
    } == {
        "b_importance": float(RENDERING_B_RELATIVE_GROWTH_RATIO),
        "merge_compress": float(RENDERING_MERGE_COMPRESS_RELATIVE_GROWTH_RATIO),
    }
    assert fixture["closed_contract"]["rendering_effective_max_chars"] == budget["rendering_effective_max_chars"]


def test_effective_budget_wins_when_it_is_tighter_than_relative_growth() -> None:
    budget = compute_rendering_node_budget(
        importance="B",
        treatment="compress",
        planned_chars=173,
        effective_max_chars=80,
        skeleton_actual_size=91,
        authorization="compression_only",
    )

    assert budget["relative_growth_max_chars"] == 100
    assert budget["rendering_effective_max_chars"] == 80


def test_prompt_and_validator_share_exact_authoritative_rendering_budget() -> None:
    node = _fixture()["node"]
    generator_input = _generator_input(node)
    skeleton_coverage = _skeleton_coverage(node)
    prompt = render_coverage_prompt_contract(
        "generator_rendering",
        {
            "generator_input": generator_input,
            "validated_skeleton": {
                "content": "x" * node["skeleton_actual_size"],
                "draft_coverage": skeleton_coverage,
            },
        },
    )
    prompt_contract = yaml.safe_load(prompt.split("\n", 1)[1])
    prompt_budget = prompt_contract["draft_coverage_contract"]["plan_nodes"][0]["rendering_budget_contract"]
    report, errors, codes = _budget_validation(
        generator_input,
        {"nodes": [{"plan_node_id": node["node_id"], "actual_size": 100}]},
        stage="rendering",
        skeleton_coverage=skeleton_coverage,
    )
    validator_budget = report["by_node"][0]["authoritative_budget"]

    assert prompt_budget == validator_budget
    assert prompt_budget["rendering_effective_max_chars"] == 100
    assert prompt_budget["instruction"] == (
        "rendered coverage actual_size must not exceed rendering_effective_max_chars"
    )
    assert errors == []
    assert codes == {}


@pytest.mark.parametrize("actual_size", [101, 103])
def test_rendering_values_over_authoritative_100_are_rejected(actual_size: int) -> None:
    node = _fixture()["node"]
    generator_input = _generator_input(node)
    report, errors, codes = _budget_validation(
        generator_input,
        {"nodes": [{"plan_node_id": node["node_id"], "actual_size": actual_size}]},
        stage="rendering",
        skeleton_coverage=_skeleton_coverage(node),
    )

    assert report["by_node"][0]["authoritative_budget"]["rendering_effective_max_chars"] == 100
    assert errors == [
        f"{node['node_id']}: B node expanded during rendering",
        f"{node['node_id']}: merge/compress node expanded during rendering",
    ]
    assert codes[node["node_id"]] == "GENERATOR_B_NODE_EXPANDED"
