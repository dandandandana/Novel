from __future__ import annotations

import copy

from novel_rag.documents import RagDocument, validate_document
from novel_rag.service import load_valid_documents

from .audit_support import AUDIT_DOC_IDS, audit_document, initialize_audit_library


def _document(tmp_path, value):
    path = tmp_path / "audit.yaml"
    return RagDocument(path, value["metadata"], {"audit": value["audit"]})


def test_audit_specs_validate_and_have_nine_active_modules(tmp_path):
    initialize_audit_library(tmp_path)
    documents, issues = load_valid_documents(tmp_path)
    audits = [document for document in documents if document.metadata.get("document_type") == "audit_spec"]
    assert not issues
    assert {document.document_id for document in audits} == set(AUDIT_DOC_IDS)


def test_audit_schema_rejects_runtime_content_and_invalid_check_mode(tmp_path):
    value = audit_document("audit-style")
    value["audit"]["checks"][0]["check_mode"] = "model_guess"
    value["audit"]["revision_plan"] = {"ordered_actions": []}
    errors = validate_document(_document(tmp_path, value))
    assert any("check_mode" in error for error in errors)
    assert any("一次性 runtime" in error for error in errors)


def test_master_dimension_order_is_fixed(tmp_path):
    value = audit_document("audit-master")
    value["audit"]["dimensions"] = list(reversed(value["audit"]["dimensions"]))
    errors = validate_document(_document(tmp_path, value))
    assert any("固定顺序" in error for error in errors)


def test_factual_override_cannot_weaken_mandatory_checks(tmp_path):
    value = audit_document("audit-continuity", story_id="fixture", timeline_id="main", scope="story", enforcement="preferred")
    errors = validate_document(_document(tmp_path, value))
    assert any("事实类 override" in error for error in errors)


def test_style_wording_cannot_fallback_to_judgment(tmp_path):
    value = copy.deepcopy(audit_document("audit-wording"))
    value["audit"]["fallback_policy"]["allowed"] = ["judgment", "local_revision"]
    errors = validate_document(_document(tmp_path, value))
    assert any("不得把局部问题" in error for error in errors)
