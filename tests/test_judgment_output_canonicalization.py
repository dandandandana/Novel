from __future__ import annotations

import copy

import pytest

from novel_rag.judgment_contract import (
    JudgmentCanonicalizationError,
    canonicalize_generation_plan,
    collect_contract_issues,
)


IDS = ["n1", "n2", "n3"]


def rows():
    return [{"outline_node_id": value, "payload": index} for index, value in enumerate(IDS)]


def test_canonical_mapping_is_noop():
    value = {"outline_coverage": {"expected_node_count": 3, "covered_node_count": 3, "nodes": rows()}}
    result, report = canonicalize_generation_plan(value, IDS)
    assert result == value and report["changed"] is False


def test_list_becomes_mapping_without_reordering_or_content_change():
    source = rows()
    result, report = canonicalize_generation_plan({"outline_coverage": source}, IDS)
    assert result["outline_coverage"]["nodes"] == source
    assert report["changes"] == [{"path": "outline_coverage", "operation": "list_to_mapping"}]


def test_counts_are_derived_from_input_not_model():
    value = {"outline_coverage": {"expected_node_count": 99, "covered_node_count": -1, "nodes": rows()}}
    result, _ = canonicalize_generation_plan(value, IDS)
    assert result["outline_coverage"]["expected_node_count"] == 3
    assert result["outline_coverage"]["covered_node_count"] == 3


@pytest.mark.parametrize(
    ("bad_rows", "code"),
    [
        ([{"outline_node_id": "n1"}, {"outline_node_id": "n1"}, {"outline_node_id": "n3"}], "JUDGMENT_OUTPUT_COVERAGE_DUPLICATE"),
        ([{"outline_node_id": "n1"}, {"outline_node_id": "n2"}, {"outline_node_id": "alien"}], "JUDGMENT_OUTPUT_COVERAGE_UNKNOWN_NODE"),
        ([{"outline_node_id": "n1"}, {"outline_node_id": "n2"}], "JUDGMENT_OUTPUT_COVERAGE_MISSING_NODE"),
    ],
)
def test_bad_coverage_identity_is_rejected(bad_rows, code):
    with pytest.raises(JudgmentCanonicalizationError) as error:
        canonicalize_generation_plan({"outline_coverage": bad_rows}, IDS)
    assert error.value.issue.code == code


def test_explicit_historical_aliases_are_supported():
    value = {"outline_coverage": {"expected_count": 3, "covered_count": 3, "coverage": rows()}}
    result, _ = canonicalize_generation_plan(value, IDS)
    assert set(result["outline_coverage"]) == {"expected_node_count", "covered_node_count", "nodes"}


def test_unknown_field_is_preserved_and_reported_not_deleted():
    value = {"outline_coverage": {"expected_node_count": 3, "covered_node_count": 3, "nodes": rows()}, "mystery": 7}
    result, _ = canonicalize_generation_plan(value, IDS)
    assert result["mystery"] == 7
    assert any(issue.code == "JUDGMENT_OUTPUT_UNKNOWN_FIELD" and issue.path == "mystery" for issue in collect_contract_issues(result))


def test_complete_disposition_is_not_mapped():
    coverage_rows = rows()
    coverage_rows[0]["disposition"] = "complete"
    result, _ = canonicalize_generation_plan({"outline_coverage": coverage_rows}, IDS)
    assert result["outline_coverage"]["nodes"][0]["disposition"] == "complete"


def test_importance_is_unchanged():
    coverage_rows = rows()
    coverage_rows[0]["importance"] = "S"
    result, _ = canonicalize_generation_plan({"outline_coverage": coverage_rows}, IDS)
    assert result["outline_coverage"]["nodes"][0]["importance"] == "S"


def test_scene_order_is_unchanged():
    value = {"scene_order": ["s2", "s1"], "outline_coverage": rows()}
    result, _ = canonicalize_generation_plan(value, IDS)
    assert result["scene_order"] == ["s2", "s1"]


def test_canonicalization_is_idempotent():
    once, _ = canonicalize_generation_plan({"outline_coverage": rows()}, IDS)
    twice, second_report = canonicalize_generation_plan(copy.deepcopy(once), IDS)
    assert twice == once and second_report["changed"] is False
