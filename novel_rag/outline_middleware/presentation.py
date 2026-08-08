from __future__ import annotations

from typing import Any, Mapping


_ACTIONS = {
    "retry_analysis": ("Retry analysis", "Retry semantic analysis after a failed attempt", "normal"),
    "analyze_outline_import": ("分析大纲", "生成可编辑的大纲导入建议", "normal"),
    "update_outline_proposal": ("修改建议", "编辑层级、坐标、内容与导入意图", "normal"),
    "validate_outline_proposal": ("检查建议", "调用 Outline Core 生成确定性计划与预览", "normal"),
    "confirm_outline_import": ("确认导入", "按精确计划和文档哈希发布", "danger"),
    "cancel_outline_import": ("暂不导入", "取消本次交互，不修改正式大纲", "normal"),
}


def _analysis_projection(snapshot: Mapping[str, Any]) -> tuple[bool | None, str | None]:
    expected = {
        "STAGED": "analyze_outline_import",
        "ANALYSIS_FAILED": "retry_analysis",
    }.get(str(snapshot.get("state")))
    if expected is None:
        return None, None
    if expected in snapshot.get("capabilities", ()):
        return True, None
    return False, "PROPOSAL_BACKEND_UNAVAILABLE"


def present_snapshot(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    analysis_available, analysis_reason = _analysis_projection(snapshot)
    public = {
        key: snapshot.get(key)
        for key in (
            "schema_version", "import_id", "target_scope", "state", "source_kind",
            "formal_outline_snapshot_token", "source_upload_id",
            "source_upload_sha256", "proposal_sha256", "validation_sha256", "plan_sha256",
            "preview_sha256", "verification_sha256", "snapshot_token", "created_at",
            "updated_at", "last_error", "production_effect",
        )
        if key in snapshot
    }
    public["source_kind"] = str(snapshot.get("source_kind") or "upload")
    public["formal_outline_snapshot_token"] = snapshot.get("formal_outline_snapshot_token")
    public["actions"] = [
        {
            "command": command,
            "label": _ACTIONS.get(command, (command, "", "normal"))[0],
            "description": _ACTIONS.get(command, (command, "", "normal"))[1],
            "danger_level": _ACTIONS.get(command, (command, "", "normal"))[2],
            "enabled": True,
        }
        for command in snapshot.get("capabilities", [])
    ]
    public["analysis_available"] = analysis_available
    public["analysis_unavailable_reason"] = analysis_reason
    return public


def present_plan_preview(plan: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": plan.get("schema_version"),
        "import_id": plan.get("import_id"),
        "target_scope": plan.get("target_scope"),
        "source_upload_sha256": plan.get("source_upload_sha256"),
        "documents": [
            {
                key: row.get(key)
                for key in (
                    "proposal_document_id", "normalized_document_sha256", "resolved_level",
                    "resolved_coordinate", "operation", "current_version", "proposed_version",
                    "target_dependency_sha256", "validation_status", "diff",
                )
            }
            for row in plan.get("documents", [])
        ],
        "outline_import_plan_sha256": plan.get("outline_import_plan_sha256"),
        "approval_required": True,
    }
