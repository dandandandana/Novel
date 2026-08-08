from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from novel_rag.audit import (
    AUDIT_COMPLETION_REQUIRED_FIELDS,
    AUDIT_DIMENSIONS,
    AUDIT_DIMENSION_RESULT_REQUIRED_FIELDS,
    AUDIT_DIMENSION_STATUSES,
    AUDIT_REPORT_METADATA_REQUIRED_FIELDS,
    AUDIT_REPORT_REQUIRED_FIELDS,
    AUDIT_REPORT_RESULTS,
    AUDIT_SUMMARY_REQUIRED_FIELDS,
    AuditPipelineError,
    _audit_output_schema,
    _parse_audit_output,
    audit_outer_contract_payload,
    audit_report_schema,
    canonicalize_audit_outer_aliases,
    render_audit_outer_prompt_contract,
    render_audit_outer_template_contract,
    render_audit_issue_template_contract,
    validate_audit_report,
)


ROOT = Path(__file__).resolve().parents[1]
REAL_12_FIXTURE = ROOT / "tests/fixtures/audit-real-12-outer-contract.json"
AUDIT_TEMPLATE = ROOT / "novel-rag/shared/templates/audit-report.yaml"


def _fixture() -> dict:
    return json.loads(REAL_12_FIXTURE.read_text(encoding="utf-8"))


def test_real_12_outer_failure_is_preserved_without_synthesizing_missing_fields():
    fixture = _fixture()
    assert fixture["source_response_sha256"] == "4be9b55c71eebb9a781c428103a06bcea8557b2d68c5c855d9c8a1aca9f26632"

    report = _parse_audit_output(fixture["response"])

    assert report["metadata"]["result"] == "pass"
    assert "status" not in report["metadata"]
    assert "created_at" not in report["metadata"]
    assert report["summary"]["issue_count"] == 1
    assert report["summary"]["blocking_count"] == 0
    assert "rerun_required" not in report["summary"]
    assert "recommended_fallback_stage" not in report["summary"]
    assert all(row["status"] == "pass" for row in report["dimension_results"])
    assert all("checks_total" not in row and "checks_passed" not in row for row in report["dimension_results"])
    assert not set(AUDIT_COMPLETION_REQUIRED_FIELDS).issubset(report["completion"])

    audit_input = {
        "metadata": {
            "task_id": report["metadata"]["task_id"],
            "audit_run_id": report["metadata"]["audit_run_id"],
        },
        "rendered_draft": {"content": "x" * 500},
    }
    with pytest.raises(AuditPipelineError) as caught:
        validate_audit_report(report, audit_input)
    assert caught.value.code == "AUDIT_REPORT_INVALID"
    errors = caught.value.details["errors"]
    assert "metadata.status 必须为 runtime" in errors
    assert "metadata.created_at 缺失" in errors
    assert "summary 与 issues/release gate 不一致" in errors
    assert "completion 与 release gate 不一致" in errors


def test_outer_aliases_promote_only_recognized_unambiguous_values():
    report = canonicalize_audit_outer_aliases({
        "metadata": {"result": "failed"},
        "dimension_results": [{"dimension": "wording", "result": "passed_with_warnings", "issue_ids": ["i-1"]}],
        "summary": {"total_issues": 1, "blocking_issue_count": 0},
    })
    assert report["metadata"]["result"] == "fail"
    assert report["dimension_results"][0]["status"] == "pass_with_warnings"
    assert report["dimension_results"][0]["issues"] == ["i-1"]
    assert report["summary"]["issue_count"] == 1
    assert report["summary"]["blocking_count"] == 0
    assert "completion" not in report


@pytest.mark.parametrize(
    ("report", "path"),
    [
        ({"dimension_results": [{"result": "passed", "status": "fail"}]}, "dimension_results[0].result"),
        ({"dimension_results": [{"issue_ids": ["a"], "issues": ["b"]}]}, "dimension_results[0].issue_ids"),
        ({"summary": {"total_issues": 1, "issue_count": 2}}, "summary.total_issues"),
        ({"summary": {"blocking_issue_count": 0, "blocking_count": 1}}, "summary.blocking_issue_count"),
    ],
)
def test_outer_alias_conflicts_fail_without_overwrite(report, path):
    with pytest.raises(AuditPipelineError) as caught:
        canonicalize_audit_outer_aliases(report)
    assert caught.value.code == "AUDIT_OUTER_ALIAS_CONFLICT"
    assert caught.value.details["path"] == path


def test_outer_prompt_validator_transport_schema_and_template_share_one_contract():
    contract = audit_outer_contract_payload()
    schema = audit_report_schema()
    output_schema = _audit_output_schema()["properties"]["audit_report"]
    prompt_yaml = render_audit_outer_prompt_contract().split("\n", 1)[1]
    prompt_contract = yaml.safe_load(prompt_yaml)["authoritative_audit_outer_contract"]
    template_text = AUDIT_TEMPLATE.read_text(encoding="utf-8")

    assert contract["schema"] == schema == output_schema
    assert prompt_contract == contract
    assert template_text.startswith(render_audit_outer_template_contract() + render_audit_issue_template_contract())
    assert schema["required"] == list(AUDIT_REPORT_REQUIRED_FIELDS)
    assert schema["properties"]["metadata"]["required"] == list(AUDIT_REPORT_METADATA_REQUIRED_FIELDS)
    assert schema["properties"]["metadata"]["properties"]["result"]["enum"] == list(AUDIT_REPORT_RESULTS)
    dimension_schema = schema["properties"]["dimension_results"]
    assert dimension_schema["minItems"] == dimension_schema["maxItems"] == len(AUDIT_DIMENSIONS)
    assert [row["properties"]["dimension"]["const"] for row in dimension_schema["prefixItems"]] == list(AUDIT_DIMENSIONS)
    assert all(row["required"] == list(AUDIT_DIMENSION_RESULT_REQUIRED_FIELDS) for row in dimension_schema["prefixItems"])
    assert all(row["properties"]["status"]["enum"] == list(AUDIT_DIMENSION_STATUSES) for row in dimension_schema["prefixItems"])
    assert dimension_schema["items"] is False
    assert schema["properties"]["summary"]["required"] == list(AUDIT_SUMMARY_REQUIRED_FIELDS)
    assert schema["properties"]["completion"]["required"] == list(AUDIT_COMPLETION_REQUIRED_FIELDS)
