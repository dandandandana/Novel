from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

import yaml

from ..layout import story_registry_root, validate_story_id
from ..runtime import RuntimeStore
from .errors import GuiMiddlewareError


def _read_yaml(path: Path) -> dict[str, Any]:
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise GuiMiddlewareError("REGISTRY_UNAVAILABLE", "无法读取作品注册信息。", details={"name": path.name}) from exc
    return dict(value) if isinstance(value, Mapping) else {}


class ScopeGuard:
    def __init__(self, library_root: Path) -> None:
        self.library_root = library_root.resolve()
        self.store = RuntimeStore(self.library_root)

    @staticmethod
    def logical_id(value: str, label: str) -> str:
        if not value or any(part in value for part in ("/", "\\", "..", ":")):
            raise GuiMiddlewareError("INVALID_LOGICAL_ID", f"{label} 不是有效的逻辑标识。")
        return value

    def story(self, story_id: str) -> dict[str, Any]:
        self.logical_id(story_id, "story_id")
        try:
            validate_story_id(story_id)
        except ValueError as exc:
            raise GuiMiddlewareError("STORY_NOT_FOUND", "作品不存在。") from exc
        rows = _read_yaml(self.library_root / "registry" / "stories.yaml").get("stories", [])
        row = next((item for item in rows if isinstance(item, Mapping) and item.get("story_id") == story_id), None)
        if row is None:
            raise GuiMiddlewareError("STORY_NOT_FOUND", "作品不存在。", details={"story_id": story_id})
        return dict(row)

    def timeline(self, story_id: str, timeline_id: str) -> dict[str, Any]:
        self.story(story_id)
        self.logical_id(timeline_id, "timeline_id")
        rows = _read_yaml(story_registry_root(self.library_root, story_id) / "timelines.yaml").get("timelines", [])
        row = next(
            (item for item in rows if isinstance(item, Mapping) and item.get("story_id") == story_id and item.get("timeline_id") == timeline_id),
            None,
        )
        if row is None:
            raise GuiMiddlewareError("TIMELINE_SCOPE_MISMATCH", "世界线不属于当前作品。", details={"story_id": story_id, "timeline_id": timeline_id})
        return dict(row)

    def task(self, story_id: str, timeline_id: str, task_id: str) -> dict[str, Any]:
        self.timeline(story_id, timeline_id)
        self.logical_id(task_id, "task_id")
        try:
            value = self.store.load(task_id, story_id=story_id, recover=False)
        except Exception as exc:
            raise GuiMiddlewareError("TASK_SCOPE_MISMATCH", "任务不属于当前作品。", details={"task_id": task_id}) from exc
        task = value["runtime_task"]
        identity = task.get("identity", {})
        if identity.get("story_id") != story_id or identity.get("timeline_id") != timeline_id:
            raise GuiMiddlewareError("TASK_SCOPE_MISMATCH", "任务不属于当前作品或世界线。", details={"task_id": task_id})
        return task

    def artifact(self, story_id: str, timeline_id: str, task_id: str, artifact_id: str, *, artifact_type: str | None = None) -> dict[str, Any]:
        task = self.task(story_id, timeline_id, task_id)
        row = next((item for item in task.get("artifacts", []) if isinstance(item, Mapping) and item.get("artifact_id") == artifact_id), None)
        if row is None or (artifact_type and row.get("artifact_type") != artifact_type):
            raise GuiMiddlewareError("ARTIFACT_SCOPE_MISMATCH", "Artifact 不属于当前任务。", details={"artifact_id": artifact_id})
        self.store.verify_artifact({"runtime_task": task}, row)
        return dict(row)

    def artifact_type(self, story_id: str, timeline_id: str, task_id: str, artifact_type: str) -> dict[str, Any]:
        task = self.task(story_id, timeline_id, task_id)
        rows = [item for item in task.get("artifacts", []) if isinstance(item, Mapping) and item.get("artifact_type") == artifact_type]
        if not rows:
            raise GuiMiddlewareError("ARTIFACT_SCOPE_MISMATCH", f"任务没有 {artifact_type} artifact。")
        row = dict(rows[-1])
        self.store.verify_artifact({"runtime_task": task}, row)
        return row

    def exact_hash(self, story_id: str, timeline_id: str, task_id: str, artifact_type: str, expected_sha256: str, *, stale_code: str) -> dict[str, Any]:
        row = self.artifact_type(story_id, timeline_id, task_id, artifact_type)
        if row.get("sha256") != expected_sha256:
            raise GuiMiddlewareError(stale_code, "页面中的 Artifact 已过期，请刷新后重试。", recoverable=True)
        return row

