from __future__ import annotations

from typing import Any, Mapping

from .errors import GuiMiddlewareError


def require_current_snapshot(current: Mapping[str, Any], supplied_token: str) -> None:
    current_token = str(current.get("snapshot_token") or "")
    if not supplied_token or supplied_token != current_token:
        raise GuiMiddlewareError(
            "SNAPSHOT_CONFLICT",
            "任务状态已经变化，请刷新后重试。",
            recoverable=True,
            details={"current_snapshot_token": current_token},
        )


def content_reference(task_id: str, artifact: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "content_ref": f"artifact:{task_id}:{artifact.get('artifact_id')}",
        "content_sha256": artifact.get("sha256"),
        "artifact_type": artifact.get("artifact_type"),
    }

