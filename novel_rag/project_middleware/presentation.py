from __future__ import annotations

from typing import Any, Mapping

from .contracts import ProjectInitializationView


_MESSAGES = {
    "CREATED": "项目创建请求已记录。",
    "INITIALIZING": "正在创建项目。",
    "INITIALIZATION_FAILED": "项目创建未完成，可查看原因后重试。",
    "VERIFYING": "项目资源已创建，正在验证。",
    "READY": "项目已创建，可以打开。",
}


def present_initialization(value: Mapping[str, Any]) -> dict[str, Any]:
    state = str(value.get("state", "CREATED"))
    return ProjectInitializationView(
        initialization_id=str(value.get("initialization_id", "")),
        command_id=str(value.get("command_id", "")),
        story_id=str(value.get("story_id", "")),
        timeline_id=str(value.get("timeline_id", "")),
        title=str(value.get("title", "")),
        description=str(value.get("description", "")),
        state=state,
        current_step=str(value.get("current_step", "")),
        failure=dict(value["failure"]) if isinstance(value.get("failure"), Mapping) else None,
        verification=dict(value.get("verification", {})),
        capabilities=dict(value.get("capabilities", {})),
        retry_allowed=bool((value.get("capabilities") or {}).get("retry_project_initialization", False)),
        user_message=_MESSAGES.get(state, "项目状态未知。"),
    ).as_dict()
