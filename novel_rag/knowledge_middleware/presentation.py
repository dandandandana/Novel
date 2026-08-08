from __future__ import annotations

from typing import Any, Mapping

from novel_rag.knowledge.contracts import KNOWLEDGE_KIND_TO_DOCUMENT_TYPE

from .contracts import (
    ACTION_PRESENTATION,
    DUPLICATE_STATUS_LABELS,
    KNOWLEDGE_KIND_LABELS,
    STATE_PRESENTATION,
    VALIDATION_ERROR_LABELS,
)


def _analysis_projection(snapshot: Mapping[str, Any]) -> tuple[bool | None, str | None]:
    expected = {
        "STAGED": "analyze_import",
        "ANALYSIS_FAILED": "retry_analysis",
    }.get(str(snapshot.get("state")))
    if expected is None:
        return None, None
    if expected in snapshot.get("capabilities", ()):
        return True, None
    return False, "PROPOSAL_BACKEND_UNAVAILABLE"


def present_snapshot(snapshot: Mapping[str, Any], *, developer: bool = False) -> dict[str, Any]:
    analysis_available, analysis_reason = _analysis_projection(snapshot)
    actions = []
    for command in snapshot.get("capabilities", []):
        label, description, danger = ACTION_PRESENTATION.get(
            str(command), (str(command), "服务端允许的操作", "normal"),
        )
        actions.append({
            "command": command, "label": label, "description": description,
            "danger_level": danger, "enabled": True,
        })
    public = {
        key: snapshot.get(key)
        for key in (
            "schema_version", "import_id", "scope", "state", "source_upload_sha256",
            "proposal_sha256", "validation_sha256", "plan_sha256", "preview_sha256",
            "approval_sha256", "transaction_id", "verification_sha256", "snapshot_token",
            "production_effect", "created_at", "updated_at", "last_error",
            "cleanup_eligible",
        )
        if key in snapshot
    }
    public["actions"] = actions
    public["analysis_available"] = analysis_available
    public["analysis_unavailable_reason"] = analysis_reason
    label, description = STATE_PRESENTATION.get(
        str(snapshot.get("state")), ("状态需要新版客户端支持", "当前操作已安全停用。"),
    )
    public["state_label"] = label
    public["state_description"] = description
    if developer:
        public["diagnostics"] = {
            "artifact_identities": {
                key: snapshot.get(key) for key in (
                    "proposal_sha256", "validation_sha256", "plan_sha256",
                    "approval_sha256", "transaction_id", "verification_sha256",
                )
            }
        }
    return public


def present_library_document(metadata: Mapping[str, Any], *, source: str) -> dict[str, Any]:
    document_type = str(metadata.get("document_type", ""))
    supersedes_value = metadata.get("supersedes")
    supersedes = supersedes_value if isinstance(supersedes_value, list) else ([supersedes_value] if supersedes_value else [])
    return {
        "document_id": metadata.get("document_id"),
        "title": metadata.get("title"),
        "type": document_type,
        "entity": metadata.get("entity"),
        "status": metadata.get("status"),
        "version": metadata.get("version"),
        "updated_at": metadata.get("updated_at"),
        "searchable": metadata.get("status") in {"active", "canon"},
        "canon_authority": document_type == "canon",
        "source": source,
        "scope": {"story_id": metadata.get("story_id"), "timeline_id": metadata.get("timeline_id")},
        "supersedes": [str(value) for value in supersedes],
    }


def present_proposal(proposal: Mapping[str, Any]) -> dict[str, Any]:
    """Expose editable proposal fields and machine-authoritative kind options."""
    return {
        "schema_version": proposal.get("schema_version"),
        "import_id": proposal.get("import_id"),
        "source_upload_sha256": proposal.get("source_upload_sha256"),
        "knowledge_kind_options": [
            {
                "knowledge_kind": kind,
                "document_type": document_type,
                "label": KNOWLEDGE_KIND_LABELS.get(kind, kind),
            }
            for kind, document_type in KNOWLEDGE_KIND_TO_DOCUMENT_TYPE.items()
        ],
        "documents": [
            {
                "proposal_document_id": row.get("proposal_document_id"),
                "title": row.get("title"),
                "knowledge_kind": row.get("knowledge_kind"),
                "proposed_document_type": row.get("proposed_document_type"),
                "entity": row.get("entity"),
                "metadata": row.get("metadata") if isinstance(row.get("metadata"), Mapping) else {},
                "normalized_content": row.get("normalized_content"),
                "document_key_intention": row.get("document_key_intention") or row.get("proposal_document_id"),
                "version_intention": row.get("version_intention"),
                "semantic_conflict_advisories": list(row.get("semantic_conflict_advisories") or []),
                "retrieval_queries": [str(value) for value in row.get("retrieval_queries") or []],
                "included": row.get("included", True) is not False,
            }
            for row in proposal.get("documents", [])
            if isinstance(row, Mapping)
        ],
    }


def present_validation(validation: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": validation.get("schema_version"),
        "status": validation.get("status"),
        "errors": [
            {
                "code": row.get("code"),
                "field": row.get("field"),
                "message": VALIDATION_ERROR_LABELS.get(str(row.get("code")), "请修改此字段后重新检查。"),
            }
            for row in validation.get("errors", [])
            if isinstance(row, Mapping)
        ],
        "included_documents": validation.get("included_documents"),
        "validation_sha256": validation.get("validation_sha256"),
    }


def present_preview(preview: Mapping[str, Any]) -> dict[str, Any]:
    """Remove Core storage destinations while preserving exact approval identities."""
    return {
        "schema_version": preview.get("schema_version"),
        "import_id": preview.get("import_id"),
        "target_scope": preview.get("target_scope"),
        "source_upload_sha256": preview.get("source_upload_sha256"),
        "import_plan_sha256": preview.get("import_plan_sha256"),
        "preview_sha256": preview.get("preview_sha256"),
        "documents": [
            ({
                key: row.get(key)
                for key in (
                    "proposal_document_id", "normalized_document_sha256", "title", "document_type",
                    "resolved_document_key", "current_version", "proposed_version", "resolved_supersedes",
                    "duplicate_status", "semantic_conflict_advisories", "retrieval_queries",
                    "validation_status", "structural_conflicts", "diff", "index_effect",
                )
            } | {
                "duplicate_label": DUPLICATE_STATUS_LABELS.get(
                    str(row.get("duplicate_status")), "版本状态需要新版客户端支持",
                ),
                "index_effect_label": "仅更新当前作品与时间线的检索索引",
            })
            for row in preview.get("documents", [])
            if isinstance(row, Mapping)
        ],
        "structural_conflicts": preview.get("structural_conflicts", []),
        "approval_required": bool(preview.get("approval_required", True)),
    }


def present_verification(verification: Mapping[str, Any]) -> dict[str, Any]:
    return {
        key: verification.get(key)
        for key in (
            "schema_version", "target_scope", "document_indexed",
            "missing_documents", "chunk_count", "positive_queries",
            "isolation_queries", "deprecated_retrieved", "draft_retrieved",
            "cross_story_leaks", "runtime_artifact_indexed",
            "unapproved_proposal_indexed", "quarantine_upload_indexed",
            "status", "verification_sha256",
        )
    }
