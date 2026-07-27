from __future__ import annotations

from novel_rag.audit import _load_audit_context, evaluate_release_gate, run_audit, validate_audit_report

from .audit_support import DeterministicAuditExecutor, prepare_audit_runtime


def _gate(tmp_path, mode):
    root = tmp_path / mode
    index_root = prepare_audit_runtime(root)
    context = _load_audit_context(root, index_root, story_id="outline-pipeline-fixture")
    modules, wrapper = context[1], context[-1]
    report = run_audit(DeterministicAuditExecutor(mode), modules, wrapper)
    validate_audit_report(report, wrapper["audit_input"], modules)
    return evaluate_release_gate(report, modules)


def test_good_report_releases(tmp_path):
    assert _gate(tmp_path, "good")["release_allowed"] is True


def test_critical_and_major_block_release(tmp_path):
    assert _gate(tmp_path, "ruler_violation")["release_allowed"] is False
    assert _gate(tmp_path, "judgment_violation")["release_allowed"] is False


def test_nonblocking_style_warning_can_release(tmp_path):
    gate = _gate(tmp_path, "style_only")
    assert gate["release_allowed"] is True
    assert gate["counts"]["moderate"] == 1
