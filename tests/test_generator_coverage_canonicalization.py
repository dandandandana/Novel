from __future__ import annotations

import copy

from novel_rag.generator import _canonicalize_stage_coverage, run_skeleton_stage
from novel_rag.generator_coverage import canonicalize_draft_coverage

from .generator_support import DeterministicGeneratorExecutor, build_generator_fixture_context


def _context(tmp_path):
    _, _, modules, _, wrapper = build_generator_fixture_context(tmp_path)
    raw = run_skeleton_stage(DeterministicGeneratorExecutor(), modules, wrapper)
    return wrapper["generator_input"], raw


def test_canonicalization_is_idempotent_and_preserves_semantics(tmp_path):
    generator_input, raw = _context(tmp_path)
    canonical_output, first = _canonicalize_stage_coverage(generator_input, raw, stage="skeleton")
    second_output, second = _canonicalize_stage_coverage(generator_input, canonical_output, stage="skeleton")
    assert first.coverage == second.coverage == second_output["draft_coverage"]
    assert second.changes == ()
    assert [row["importance"] for row in first.coverage["nodes"]] == [
        node["importance"] for scene in generator_input["generation_plan"]["scenes"] for node in scene["nodes"]
    ]
    assert [row["treatment"] for row in first.coverage["nodes"]] == [
        node["treatment"] for scene in generator_input["generation_plan"]["scenes"] for node in scene["nodes"]
    ]


def test_explicit_aliases_and_single_span_are_normalized_but_unknowns_survive(tmp_path):
    generator_input, raw = _context(tmp_path)
    source = copy.deepcopy(raw["draft_coverage"])
    source["items"] = source.pop("nodes")
    source["unknown_root"] = "must-not-disappear"
    row = source["items"][0]
    row["output_span"] = row.pop("output_spans")[0]
    row["unknown_node"] = "must-not-disappear"
    result = canonicalize_draft_coverage(
        source,
        generation_plan=generator_input["generation_plan"],
        draft_text=raw["content"],
        stage="skeleton",
        task_identity=generator_input["metadata"],
        generation_plan_id=generator_input["provenance"]["generation_plan_id"],
        generation_plan_sha256=generator_input["validation_evidence"]["generation_plan_sha256"],
    )
    assert isinstance(result.coverage["nodes"][0]["output_spans"], list)
    assert result.coverage["unknown_root"] == "must-not-disappear"
    assert result.coverage["nodes"][0]["unknown_node"] == "must-not-disappear"


def test_naked_list_never_becomes_nodes_or_guesses_mapping(tmp_path):
    generator_input, raw = _context(tmp_path)
    result = canonicalize_draft_coverage(
        copy.deepcopy(raw["draft_coverage"]["nodes"]),
        generation_plan=generator_input["generation_plan"],
        draft_text=raw["content"],
        stage="skeleton",
        task_identity=generator_input["metadata"],
        generation_plan_id=generator_input["provenance"]["generation_plan_id"],
        generation_plan_sha256=generator_input["validation_evidence"]["generation_plan_sha256"],
    )
    assert "nodes" not in result.coverage
    assert result.coverage["legacy_list"]
    assert any(issue.code == "GENERATOR_COVERAGE_NODES_MISSING" for issue in result.issues)


def test_verified_singleton_merge_target_restores_active_plan_list_shape(tmp_path):
    generator_input, raw = _context(tmp_path)
    plan = next(
        node
        for scene in generator_input["generation_plan"]["scenes"]
        for node in scene["nodes"]
        if node.get("treatment") == "merge"
    )
    scalar_target = plan["merge_with"]
    plan["merge_with"] = [scalar_target]
    result = canonicalize_draft_coverage(
        copy.deepcopy(raw["draft_coverage"]),
        generation_plan=generator_input["generation_plan"],
        draft_text=raw["content"],
        stage="skeleton",
        task_identity=generator_input["metadata"],
        generation_plan_id=generator_input["provenance"]["generation_plan_id"],
        generation_plan_sha256=generator_input["validation_evidence"]["generation_plan_sha256"],
    )
    row = next(item for item in result.coverage["nodes"] if item["plan_node_id"] == plan["node_id"])
    assert row["merge_with"] == [scalar_target]
    assert any(change["operation"] == "restore_verified_plan_shape" for change in result.changes)
