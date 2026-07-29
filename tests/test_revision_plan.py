from __future__ import annotations

import copy
import pytest

from novel_rag.audit import AuditPipelineError, _load_audit_context, build_revision_plan, run_audit, validate_revision_plan

from .audit_support import DeterministicAuditExecutor, prepare_audit_runtime


def _plan(tmp_path, mode):
    index_root = prepare_audit_runtime(tmp_path)
    context = _load_audit_context(tmp_path, index_root, story_id="outline-pipeline-fixture")
    modules, wrapper = context[1], context[-1]
    report = run_audit(DeterministicAuditExecutor(mode), modules, wrapper)
    plan = build_revision_plan(report, wrapper["audit_input"])["revision_plan"]
    return wrapper["audit_input"], report, plan


def test_critical_revision_is_not_auto_and_reruns_upstream(tmp_path):
    audit_input, report, plan = _plan(tmp_path, "ruler_violation")
    assert plan["strategy"]["rerun_ruler"] is True
    assert plan["ordered_actions"][0]["auto_executable"] is False
    assert validate_revision_plan(plan, report, audit_input)["status"] == "passed"


def test_wording_only_is_local_and_does_not_rerun_judgment(tmp_path):
    _, _, plan = _plan(tmp_path, "wording_only")
    assert plan["strategy"]["fallback_stage"] == "local_revision"
    assert plan["strategy"]["rerun_judgment"] is False
    assert plan["strategy"]["rerun_rendering"] is False
    assert plan["ordered_actions"][0]["auto_executable"] is True


def test_global_ruler_rerun_does_not_reject_local_cosmetic_action(tmp_path):
    index_root = prepare_audit_runtime(tmp_path)
    context = _load_audit_context(tmp_path, index_root, story_id="outline-pipeline-fixture")
    modules, wrapper = context[1], context[-1]
    audit_input = wrapper["audit_input"]
    report = run_audit(DeterministicAuditExecutor("ruler_violation"), modules, wrapper)
    wording_report = run_audit(DeterministicAuditExecutor("wording_only"), modules, wrapper)
    wording_issue = copy.deepcopy(wording_report["issues"][0])
    report["issues"].append(wording_issue)
    wording_dimension = next(row for row in report["dimension_results"] if row["dimension"] == "wording")
    wording_dimension["status"] = "pass_with_warnings"
    wording_dimension["issues"] = [wording_issue["issue_id"]]
    report["summary"]["issue_count"] = 2
    report["summary"]["severity_counts"]["cosmetic"] = 1

    plan = build_revision_plan(report, audit_input)["revision_plan"]
    cosmetic_action = next(
        action for action in plan["ordered_actions"]
        if action["issue_ids"] == [wording_issue["issue_id"]]
    )

    assert plan["strategy"]["fallback_stage"] == "ruler"
    assert plan["strategy"]["rerun_judgment"] is True
    assert cosmetic_action["fallback_stage"] == "local_revision"
    assert validate_revision_plan(plan, report, audit_input)["status"] == "passed"


def test_cosmetic_action_with_upstream_fallback_is_rejected(tmp_path):
    audit_input, report, plan = _plan(tmp_path, "wording_only")
    invalid = copy.deepcopy(plan)
    invalid["ordered_actions"][0]["fallback_stage"] = "judgment"

    with pytest.raises(AuditPipelineError) as caught:
        validate_revision_plan(invalid, report, audit_input)

    assert caught.value.code == "AUDIT_PREMATURE_STYLE_FIX"


def test_revision_requires_preserve_and_prohibited_changes(tmp_path):
    audit_input, report, plan = _plan(tmp_path, "style_only")
    value = copy.deepcopy(plan)
    value["ordered_actions"][0]["preserve"] = []
    with pytest.raises(AuditPipelineError) as caught:
        validate_revision_plan(value, report, audit_input)
    assert caught.value.code == "AUDIT_REVISION_PLAN_INVALID"


def test_revision_plan_does_not_modify_draft(tmp_path):
    audit_input, report, _ = _plan(tmp_path, "character")
    before = copy.deepcopy(audit_input["rendered_draft"])
    build_revision_plan(report, audit_input)
    assert audit_input["rendered_draft"] == before
