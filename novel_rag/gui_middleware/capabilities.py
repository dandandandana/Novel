from __future__ import annotations

from typing import Any, Mapping

from .contracts import ActionCapability


PRESENTATION = {
    "resume_task": ("继续任务", "从 Runtime 的最近有效检查点继续。", "none"),
    "cancel_task": ("取消任务", "请求 Runtime 取消当前任务。", "confirm"),
    "retry_task": ("重试失败阶段", "仅重试 Runtime 明确允许的失败阶段。", "confirm"),
    "authorize_revision": ("授权选中修改", "只执行已勾选且计划允许的修改项。", "dangerous"),
    "approve_draft": ("批准并保存", "批准当前精确稿件，并进入既有 Canonical Writeback。", "dangerous"),
}


def project_capabilities(rows: list[Mapping[str, Any]]) -> tuple[dict[str, Any], ...]:
    projected: list[dict[str, Any]] = []
    for row in rows:
        command = str(row.get("command") or "unknown")
        known = command in PRESENTATION
        label, description, danger = PRESENTATION.get(command, ("需要新版客户端支持", "未知操作已安全禁用。", "unknown"))
        enabled = bool(row.get("available")) and known
        projected.append(ActionCapability(
            command=command,
            enabled=enabled,
            label=label,
            description=description,
            danger=danger,
            required_fields=tuple(str(value) for value in row.get("required_fields", [])),
            reason_code=None if enabled else str(row.get("reason_code") or ("UNKNOWN_CAPABILITY" if not known else "RUNTIME_COMMAND_NOT_AVAILABLE")),
        ).as_dict())
    return tuple(projected)

