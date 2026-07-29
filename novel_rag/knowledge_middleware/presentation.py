from __future__ import annotations

from typing import Any, Mapping

from .contracts import ACTION_PRESENTATION


def present_snapshot(snapshot: Mapping[str, Any], *, developer: bool = False) -> dict[str, Any]:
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
    }
