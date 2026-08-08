from __future__ import annotations

from typing import Any, Mapping

from .contracts import PresentedError, ProductionEffectView


WORKING_STATUS = {
    "CREATED": "preparing", "PLANNING": "preparing",
    "RULER_RUNNING": "generating", "RULER_VALIDATED": "generating",
    "JUDGMENT_RUNNING": "generating", "PLAN_VALIDATED": "generating",
    "SKELETON_RUNNING": "generating", "SKELETON_COVERAGE_VALIDATING": "generating", "SKELETON_VALIDATED": "generating",
    "RENDERING_RUNNING": "generating", "RENDERING_COVERAGE_VALIDATING": "generating", "RENDERING_VALIDATED": "reviewing",
    "AUDIT_RUNNING": "reviewing", "AUDIT_REPORT_VALIDATED": "reviewing", "REVISION_PLAN_VALIDATED": "reviewing", "STOP_BEFORE_REVISION": "reviewing",
    "REVISION_AUTHORIZED": "revising", "REVISING": "revising", "REVISED_DRAFT_VALIDATED": "revising", "REAUDIT_RUNNING": "revising", "REAUDIT_REPORT_VALIDATED": "revising",
    "AWAITING_USER_APPROVAL": "awaiting_approval", "USER_APPROVED": "saving",
    "WRITEBACK_PREPARING": "saving", "WRITEBACK_PREPARED": "saving", "WRITEBACK_VALIDATING": "saving", "WRITEBACK_VALIDATED": "saving", "WRITEBACK_COMMITTING": "saving", "WRITEBACK_ROLLING_BACK": "saving",
    "WRITEBACK_COMMITTED": "idle", "WRITEBACK_ROLLED_BACK": "failed", "FAILED": "failed", "CANCELLED": "idle",
}


def working_status(runtime_state: str | None) -> str:
    return WORKING_STATUS.get(str(runtime_state or ""), "unknown")


RUNTIME_PROGRESS = {
    "AUDIT_RUNNING": ("audit", "正在执行 Full Audit", "Runtime 正在检查当前候选稿。", True, False),
    "AUDIT_REPORT_VALIDATED": ("audit", "Full Audit 已验证", "正在解析是否允许发布或需要修订。", True, False),
    "REVISION_PLAN_VALIDATED": ("revision", "修订计划已准备", "等待作者选择并授权修订项。", False, False),
    "STOP_BEFORE_REVISION": ("revision", "等待作者处理修订计划", "未经明确授权不会启动 Reviser。", False, False),
    "REVISION_AUTHORIZED": ("revision", "修订已授权", "Runtime 正在准备执行选中的修订项。", True, False),
    "REVISING": ("revision", "正在执行授权修订", "Reviser 只处理作者明确授权的项目。", True, False),
    "REVISED_DRAFT_VALIDATED": ("revision", "修订稿已验证", "即将对修订稿执行 Re-Audit。", True, False),
    "REAUDIT_RUNNING": ("audit", "正在执行 Re-Audit", "正在确认问题是否解决以及是否引入新问题。", True, False),
    "REAUDIT_REPORT_VALIDATED": ("audit", "Re-Audit 已验证", "Runtime 正在确认是否进入批准边界。", True, False),
    "AWAITING_USER_APPROVAL": ("approval", "正文已通过审阅，等待批准", "批准将精确绑定当前展示稿。", False, False),
    "USER_APPROVED": ("state_delta", "当前稿件已精确批准", "Runtime 正在准备 State Delta 与正式写回。", True, False),
    "WRITEBACK_PREPARING": ("state_delta", "正在准备 State Delta", "正式资料尚未完成修改。", True, False),
    "WRITEBACK_PREPARED": ("writeback", "写回计划已准备", "正在执行正式事务前验证。", True, False),
    "WRITEBACK_VALIDATING": ("writeback", "正在验证写回计划", "正在检查 CAS、目标版本和事务条件。", True, False),
    "WRITEBACK_VALIDATED": ("writeback", "写回计划已验证", "即将提交 Canonical Writeback Transaction。", True, False),
    "WRITEBACK_COMMITTING": ("writeback", "正在正式保存", "事务正在按既定顺序提交，索引最后更新。", True, False),
    "WRITEBACK_ROLLING_BACK": ("writeback", "正在回滚未完成事务", "正在恢复正式资料并验证回滚结果。", True, True),
    "WRITEBACK_ROLLED_BACK": ("verification", "写回已回滚并验证", "正式资料未保留本次未完成修改。", False, True),
    "WRITEBACK_COMMITTED": ("verification", "正文已正式保存并验证", "Canonical Writeback 与索引验证已完成。", False, False),
    "FAILED": ("technical_failure", "任务遇到技术问题", "正文与已提交 Artifact 会保留，可按服务端能力重试或重新检查。", False, True),
}


def outline_binding_stale_recovery(last_error: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Project the one stale-binding failure that authors can recover themselves."""

    envelope = last_error.get("runtime_error", last_error) if isinstance(last_error, Mapping) else {}
    details = envelope.get("details", {}) if isinstance(envelope, Mapping) else {}
    code = details.get("pipeline_error_code") if isinstance(details, Mapping) else None
    if code != "OUTLINE_BINDING_STALE":
        return None
    return {
        "kind": "outline_binding_stale",
        "reason_code": "OUTLINE_BINDING_STALE",
        "message": "当前任务绑定的 Formal Outline 已失效。",
        "instruction": "请刷新 Formal Outline，确认最新内容后重新生成。",
        "target": "formal_outline",
        "can_retry": False,
    }


def runtime_progress(runtime_state: str | None, last_error: Mapping[str, Any] | None = None) -> dict[str, Any]:
    raw = str(runtime_state or "")
    phase, label, description, busy, failed = RUNTIME_PROGRESS.get(
        raw,
        ("unknown", "状态需要新版客户端支持", "已安全禁用未知状态下的操作。", False, True),
    )
    progress = {
        "phase": phase,
        "label": label,
        "description": description,
        "busy": busy,
        "failed": failed,
        "known": raw in RUNTIME_PROGRESS,
    }
    recovery = outline_binding_stale_recovery(last_error) if raw == "FAILED" else None
    if recovery is not None:
        progress.update({
            "phase": "outline_stale",
            "label": "Formal Outline 绑定已失效",
            "description": recovery["instruction"],
            "reason_code": recovery["reason_code"],
            "recovery": recovery,
        })
    return progress


def display_status(canonical_status: str, current_working_status: str) -> str:
    if canonical_status == "committed" and current_working_status == "failed":
        return "已有正式版本；当前工作任务遇到技术问题。"
    labels = {
        "idle": "已保存" if canonical_status == "committed" else "尚未开始",
        "outline_only": "已有大纲",
        "preparing": "正在准备",
        "generating": "正在生成",
        "reviewing": "等待审阅",
        "revising": "正在修订",
        "awaiting_approval": "等待你的批准",
        "saving": "正在保存并验证",
        "failed": "任务遇到问题",
        "unknown": "状态需要新版客户端支持",
    }
    return labels[current_working_status]


def production_effect(value: Mapping[str, Any] | None) -> dict[str, Any]:
    status = str((value or {}).get("status") or "unknown")
    messages = {
        "verified_unchanged": "正式资料没有被本任务修改。",
        "commit_verified": "正式资料已保存并验证。",
        "rollback_verified": "本次操作已回滚并验证。",
        "pending_verification": "正在确认正式资料状态。",
        "unknown": "当前无法确认正式资料状态，请查看开发者诊断。",
    }
    if status not in messages:
        status = "unknown"
    evidence = {key: val for key, val in dict(value or {}).items() if key != "status"}
    return ProductionEffectView(status=status, message=messages[status], evidence=evidence).as_dict()


def present_error(error: Exception, *, story_id: str | None = None, timeline_id: str | None = None, task_id: str | None = None, effect: Mapping[str, Any] | None = None) -> dict[str, Any]:
    code = str(getattr(error, "code", "UNKNOWN"))
    recoverable = bool(getattr(error, "recoverable", getattr(error, "retryable", False)))
    action = "刷新当前页面后重试。" if recoverable else "查看任务详情或开发者诊断。"
    return PresentedError(
        code=code,
        message=str(error),
        recoverable=recoverable,
        recommended_action=action,
        story_id=story_id,
        timeline_id=timeline_id,
        task_id=task_id,
        production_effect=production_effect(effect),
        developer_reference=f"task:{task_id}" if task_id else None,
    ).as_dict()
