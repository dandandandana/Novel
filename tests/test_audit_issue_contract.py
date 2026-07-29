from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
import yaml

from novel_rag.audit import (
    AUDIT_CHECK_MODES,
    AUDIT_DIMENSIONS,
    AUDIT_EVIDENCE_FIELDS,
    AUDIT_FALLBACKS,
    AUDIT_ISSUE_NONEMPTY_FIELDS,
    AUDIT_ISSUE_REQUIRED_FIELDS,
    AUDIT_SEVERITIES,
    AuditPipelineError,
    _audit_output_schema,
    _parse_audit_output,
    audit_issue_contract_payload,
    audit_issue_schema,
    render_audit_outer_template_contract,
    canonicalize_audit_issue_aliases,
    render_audit_issue_prompt_contract,
    render_audit_issue_template_contract,
)
from novel_rag.codex_executor import CodexStageExecutor


ROOT = Path(__file__).resolve().parents[1]
REAL_FAILURE_FIXTURE = ROOT / "tests/fixtures/audit-real-fallback-alias.json"
AUDIT_TEMPLATE = ROOT / "novel-rag/shared/templates/audit-report.yaml"


def _real_failure() -> dict:
    return json.loads(REAL_FAILURE_FIXTURE.read_text(encoding="utf-8"))


def test_real_failed_audit_fallback_alias_is_safely_canonicalized():
    fixture = _real_failure()
    assert fixture["source_response_sha256"] == "400c4ae4d436e5c71fbff5f817781de0085f2bea79b1858c2fda3763e61b62d2"
    original = fixture["response"]["audit_report"]["issues"][0]

    report = _parse_audit_output(fixture["response"])
    issue = report["issues"][0]

    expected = copy.deepcopy(original)
    expected["fallback_stage"] = expected.pop("fallback")
    assert issue == expected
    assert issue["fallback_stage"] == "generator_rendering"
    assert issue["revision_order"] == 1


def test_matching_alias_and_canonical_field_are_not_rewritten():
    issue = {"issue_id": "same", "fallback": "judgment", "fallback_stage": "judgment"}
    report = canonicalize_audit_issue_aliases({"issues": [issue]})
    assert report["issues"][0] == issue
    assert report["issues"][0] is not issue


def test_conflicting_alias_and_canonical_field_fail_without_overwrite():
    report = {"issues": [{"issue_id": "conflict", "fallback": "judgment", "fallback_stage": "generator_rendering"}]}
    with pytest.raises(AuditPipelineError) as caught:
        canonicalize_audit_issue_aliases(report)
    assert caught.value.code == "AUDIT_ISSUE_ALIAS_CONFLICT"
    assert report["issues"][0]["fallback_stage"] == "generator_rendering"


def test_illegal_alias_is_preserved_and_not_promoted():
    report = canonicalize_audit_issue_aliases({"issues": [{"issue_id": "illegal", "fallback": "revision"}]})
    assert report["issues"][0]["fallback"] == "revision"
    assert "fallback_stage" not in report["issues"][0]


def test_prompt_validator_transport_schema_and_template_share_one_issue_contract():
    contract = audit_issue_contract_payload()
    schema = audit_issue_schema()
    output_issue_schema = _audit_output_schema()["properties"]["audit_report"]["properties"]["issues"]["items"]
    prompt_yaml = render_audit_issue_prompt_contract().split("\n", 1)[1]
    prompt_contract = yaml.safe_load(prompt_yaml)["authoritative_audit_issue_contract"]
    template_text = AUDIT_TEMPLATE.read_text(encoding="utf-8")

    assert contract["schema"] == schema == output_issue_schema
    assert prompt_contract == contract
    assert template_text.startswith(render_audit_outer_template_contract() + render_audit_issue_template_contract())
    assert list(schema["required"]) == list(AUDIT_ISSUE_REQUIRED_FIELDS)
    assert schema["properties"]["dimension"]["enum"] == list(AUDIT_DIMENSIONS)
    assert schema["properties"]["severity"]["enum"] == list(AUDIT_SEVERITIES)
    assert schema["properties"]["check_mode"]["enum"] == list(AUDIT_CHECK_MODES)
    assert schema["properties"]["fallback_stage"]["enum"] == list(AUDIT_FALLBACKS)
    assert schema["properties"]["evidence"]["required"] == list(AUDIT_EVIDENCE_FIELDS)
    assert set(AUDIT_ISSUE_NONEMPTY_FIELDS).issubset(schema["properties"])
    assert "fallback" not in schema["properties"]


def test_real_audit_executor_prompt_embeds_generated_nested_contract(monkeypatch, tmp_path):
    calls = []

    class Completed:
        returncode = 0
        stdout = '{"type":"message"}\n'
        stderr = ""

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        output = Path(command[command.index("--output-last-message") + 1])
        output.write_text(json.dumps({"audit_report": {"issues": []}}), encoding="utf-8")
        return Completed()

    monkeypatch.setattr("novel_rag.codex_executor.subprocess.run", fake_run)
    executable = tmp_path / "codex.cmd"
    executable.write_text("fixture", encoding="utf-8")
    executor = CodexStageExecutor(workspace_root=tmp_path, artifacts_root=tmp_path / "calls", executable=str(executable))

    executor.run("audit", "fixture audit spec", {"audit_input": {}}, _audit_output_schema())

    prompt = calls[0][1]["input"]
    assert render_audit_issue_prompt_contract() in prompt
    assert "AUTHORITATIVE AUDIT OUTER audit_report CONTRACT" in prompt
    assert "Use `fallback_stage`, never the legacy" in prompt
    protocol = json.loads(
        (tmp_path / "calls" / executor.records[0].call_id / "protocol-output-contract.json").read_text(encoding="utf-8")
    )
    assert protocol["properties"]["audit_report"]["properties"]["issues"]["items"] == audit_issue_schema()
