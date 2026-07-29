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

