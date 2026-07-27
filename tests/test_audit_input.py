from __future__ import annotations

import copy
import pytest

from novel_rag.audit import AuditPipelineError, _load_audit_context, validate_audit_input

from .audit_support import prepare_audit_runtime


def _context(tmp_path):
    index_root = prepare_audit_runtime(tmp_path)
    return index_root, _load_audit_context(tmp_path, index_root, story_id="outline-pipeline-fixture")


def test_valid_audit_input_contains_minimal_validated_handoff(tmp_path):
    _, context = _context(tmp_path)
    handoff, modules, styles, *_, wrapper = context
    result = validate_audit_input(wrapper["audit_input"], handoff=handoff, audit_modules=modules, style_modules=styles)
    assert result["status"] == "passed"
    assert len(wrapper["audit_input"]["relevant_history"]) <= 1
    assert wrapper["audit_input"]["provenance"]["full_history_supplied"] is False


def test_identity_mismatch_is_rejected(tmp_path):
    _, context = _context(tmp_path)
    handoff, modules, styles, *_, wrapper = context
    value = copy.deepcopy(wrapper["audit_input"])
    value["metadata"]["chapter"] += 1
    with pytest.raises(AuditPipelineError) as caught:
        validate_audit_input(value, handoff=handoff, audit_modules=modules, style_modules=styles)
    assert caught.value.code == "AUDIT_IDENTITY_MISMATCH"


def test_missing_coverage_is_rejected(tmp_path):
    _, context = _context(tmp_path)
    handoff, modules, styles, *_, wrapper = context
    value = copy.deepcopy(wrapper["audit_input"])
    value["draft_coverage"] = {}
    with pytest.raises(AuditPipelineError) as caught:
        validate_audit_input(value, handoff=handoff, audit_modules=modules, style_modules=styles)
    assert caught.value.code == "AUDIT_COVERAGE_MISSING"


def test_cross_timeline_source_is_rejected(tmp_path):
    _, context = _context(tmp_path)
    handoff, modules, styles, *_, wrapper = context
    value = copy.deepcopy(wrapper["audit_input"])
    value["relevant_history"] = [{"story_id": "outline-pipeline-fixture", "timeline_id": "alternate"}]
    with pytest.raises(AuditPipelineError) as caught:
        validate_audit_input(value, handoff=handoff, audit_modules=modules, style_modules=styles)
    assert caught.value.code == "AUDIT_CROSS_STORY_SOURCE"


def test_production_write_target_is_rejected(tmp_path):
    _, context = _context(tmp_path)
    handoff, modules, styles, *_, wrapper = context
    value = copy.deepcopy(wrapper["audit_input"])
    value["provenance"]["write_targets"] = ["canon/chapter.yaml"]
    with pytest.raises(AuditPipelineError) as caught:
        validate_audit_input(value, handoff=handoff, audit_modules=modules, style_modules=styles)
    assert caught.value.code == "AUDIT_FORBIDDEN_PERSISTENT_WRITE"
