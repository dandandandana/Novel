from __future__ import annotations

import copy
import pytest

from novel_rag.audit import AuditPipelineError, _load_audit_context, run_audit, validate_audit_report

from .audit_support import DeterministicAuditExecutor, prepare_audit_runtime


def _report(tmp_path, mode="good"):
    index_root = prepare_audit_runtime(tmp_path)
    context = _load_audit_context(tmp_path, index_root, story_id="outline-pipeline-fixture")
    handoff, modules, styles, *_, wrapper = context
    report = run_audit(DeterministicAuditExecutor(mode), modules, wrapper)
    return wrapper["audit_input"], modules, report


@pytest.mark.parametrize("mode", ["good", "ruler_violation", "judgment_violation", "continuity", "character", "style_only", "wording_only"])
def test_fixture_reports_validate(tmp_path, mode):
    audit_input, modules, report = _report(tmp_path, mode)
    assert validate_audit_report(report, audit_input, modules)["status"] == "passed"


def test_duplicate_issue_id_is_rejected(tmp_path):
    audit_input, modules, report = _report(tmp_path, "style_only")
    duplicate = copy.deepcopy(report["issues"][0])
    report["issues"].append(duplicate)
    with pytest.raises(AuditPipelineError) as caught:
        validate_audit_report(report, audit_input, modules)
    assert caught.value.code == "AUDIT_REPORT_INVALID"


def test_missing_evidence_and_source_trace_are_rejected(tmp_path):
    audit_input, modules, report = _report(tmp_path, "character")
    report["issues"][0]["evidence"] = {"draft_spans": [], "source_ids": [], "plan_node_ids": [], "contract_items": []}
    with pytest.raises(AuditPipelineError) as caught:
        validate_audit_report(report, audit_input, modules)
    assert caught.value.code == "AUDIT_EVIDENCE_MISSING"


def test_out_of_range_draft_span_is_rejected(tmp_path):
    audit_input, modules, report = _report(tmp_path, "continuity")
    report["issues"][0]["evidence"]["draft_spans"][0]["end"] = len(audit_input["rendered_draft"]["content"]) + 1
    with pytest.raises(AuditPipelineError) as caught:
        validate_audit_report(report, audit_input, modules)
    assert caught.value.code == "AUDIT_REPORT_INVALID"


def test_missing_mandatory_dimension_is_rejected(tmp_path):
    audit_input, modules, report = _report(tmp_path)
    report["dimension_results"].pop()
    with pytest.raises(AuditPipelineError) as caught:
        validate_audit_report(report, audit_input, modules)
    assert caught.value.code == "AUDIT_MANDATORY_DIMENSION_MISSING"
