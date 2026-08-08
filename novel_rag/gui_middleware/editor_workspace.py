from __future__ import annotations

import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

import yaml

from ..file_lock import LockConflict, advisory_lock
from .errors import GuiMiddlewareError
from .scope_guard import ScopeGuard


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class EditorWorkspaceDraftStore:
    """Recoverable autosave storage outside Runtime and Production authority."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def _path(self, story_id: str, timeline_id: str, task_id: str) -> Path:
        for value, label in ((story_id, "story_id"), (timeline_id, "timeline_id"), (task_id, "task_id")):
            ScopeGuard.logical_id(value, label)
        return self.root / story_id / timeline_id / f"{task_id}.yaml"

    @staticmethod
    def _read(path: Path) -> dict[str, Any] | None:
        if not path.is_file():
            return None
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(loaded, Mapping) or not isinstance(loaded.get("editor_workspace_draft"), Mapping):
            return None
        return dict(loaded["editor_workspace_draft"])

    @staticmethod
    def _write(path: Path, value: Mapping[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = yaml.safe_dump({"editor_workspace_draft": dict(value)}, allow_unicode=True, sort_keys=False).encode("utf-8")
        descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary_name, path)
        finally:
            if os.path.exists(temporary_name):
                os.unlink(temporary_name)

    @staticmethod
    def _revision_conflict(expected: int, current: int) -> GuiMiddlewareError:
        return GuiMiddlewareError(
            "WORKSPACE_REVISION_CONFLICT",
            "编辑草稿已在另一个窗口更新，请先恢复最新版本。",
            recoverable=True,
            details={"expected_workspace_revision": expected, "current_workspace_revision": current},
        )

    def _archive_submitted(self, path: Path, value: Mapping[str, Any]) -> None:
        archive = path.parent / "submitted" / f"{path.stem}-r{value.get('workspace_revision', 0)}.yaml"
        if archive.exists():
            return
        archive.parent.mkdir(parents=True, exist_ok=True)
        self._write(archive, value)

    def save(
        self,
        *,
        story_id: str,
        timeline_id: str,
        task_id: str,
        base_artifact_id: str,
        base_sha256: str,
        editor_content: str,
        expected_workspace_revision: int = 0,
        stale_base: bool = False,
    ) -> dict[str, Any]:
        target = self._path(story_id, timeline_id, task_id)
        try:
            with advisory_lock(target.with_suffix(".lock")):
                current = self._read(target)
                current_revision = int(current.get("workspace_revision", 0)) if current else 0
                if expected_workspace_revision != current_revision:
                    raise self._revision_conflict(expected_workspace_revision, current_revision)
                if current and not current.get("submitted") and (
                    current.get("base_artifact_id") != base_artifact_id or current.get("base_sha256") != base_sha256
                ):
                    raise GuiMiddlewareError(
                        "WORKSPACE_BASE_CONFLICT",
                        "现有编辑草稿绑定了不同的基稿，请先丢弃或对照处理。",
                        recoverable=True,
                    )
                if current and current.get("submitted"):
                    self._archive_submitted(target, current)
                value = {
                    "schema_version": "editor-workspace-draft-v1.0",
                    "story_id": story_id,
                    "timeline_id": timeline_id,
                    "task_id": task_id,
                    "base_artifact_id": base_artifact_id,
                    "base_sha256": base_sha256,
                    "workspace_revision": current_revision + 1,
                    "editor_content": editor_content,
                    "updated_at": _now(),
                    "stale_base": stale_base,
                    "submitted": False,
                    "submission_receipt": None,
                    "runtime_artifact": False,
                    "audited": False,
                    "approved": False,
                    "indexed": False,
                    "production_effect": False,
                }
                self._write(target, value)
                return {"editor_workspace_draft": value}
        except LockConflict as exc:
            raise GuiMiddlewareError("WORKSPACE_BUSY", "编辑草稿正在由另一个窗口保存，请稍后重试。", recoverable=True) from exc

    def load(self, *, story_id: str, timeline_id: str, task_id: str) -> dict[str, Any] | None:
        value = self._read(self._path(story_id, timeline_id, task_id))
        return {"editor_workspace_draft": value} if value else None

    def delete(
        self,
        *,
        story_id: str,
        timeline_id: str,
        task_id: str,
        expected_workspace_revision: int | None = None,
    ) -> bool:
        path = self._path(story_id, timeline_id, task_id)
        try:
            with advisory_lock(path.with_suffix(".lock")):
                current = self._read(path)
                current_revision = int(current.get("workspace_revision", 0)) if current else 0
                if expected_workspace_revision is not None and expected_workspace_revision != current_revision:
                    raise self._revision_conflict(expected_workspace_revision, current_revision)
                existed = current is not None
                path.unlink(missing_ok=True)
                return existed
        except LockConflict as exc:
            raise GuiMiddlewareError("WORKSPACE_BUSY", "编辑草稿正在由另一个窗口保存，请稍后重试。", recoverable=True) from exc

    def submit(
        self,
        *,
        story_id: str,
        timeline_id: str,
        task_id: str,
        base_artifact_id: str,
        base_sha256: str,
        editor_content: str,
        stale_base: bool,
        dispatch: Callable[[], Mapping[str, Any]],
    ) -> dict[str, Any]:
        path = self._path(story_id, timeline_id, task_id)
        try:
            with advisory_lock(path.with_suffix(".lock")):
                current = self._read(path)
                if not current or current.get("submitted"):
                    raise GuiMiddlewareError("WORKSPACE_NOT_READY", "没有可提交的已保存作者草稿。", recoverable=True)
                if stale_base or current.get("stale_base"):
                    raise GuiMiddlewareError("WORKSPACE_BASE_STALE", "Runtime 当前稿件已变化，不能静默提交旧基稿。", recoverable=True)
                if current.get("base_artifact_id") != base_artifact_id or current.get("base_sha256") != base_sha256:
                    raise GuiMiddlewareError("WORKSPACE_BASE_STALE", "提交请求与已保存基稿不一致。", recoverable=True)
                if current.get("editor_content") != editor_content:
                    raise GuiMiddlewareError("WORKSPACE_REVISION_CONFLICT", "提交内容不是服务器上最新的自动保存版本。", recoverable=True)
                result = dict(dispatch())
                current.update({
                    "submitted": True,
                    "submission_receipt": dict(result.get("command_receipt", {})),
                    "updated_at": _now(),
                })
                self._write(path, current)
                return result
        except LockConflict as exc:
            raise GuiMiddlewareError("WORKSPACE_BUSY", "编辑草稿正在由另一个窗口保存，请稍后重试。", recoverable=True) from exc


class EditorWorkspaceApplicationService:
    """Application workflow for autosave and explicit author submission."""

    def __init__(self, store: EditorWorkspaceDraftStore, queries: Any, commands: Any) -> None:
        self.store = store
        self.queries = queries
        self.commands = commands

    def _authority(self, story_id: str, timeline_id: str, task_id: str) -> tuple[dict[str, Any], str, str]:
        snapshot = self.queries.get_task_snapshot(story_id, timeline_id, task_id)
        active = snapshot.get("active_draft")
        if not isinstance(active, Mapping) or not active.get("artifact_id") or not active.get("sha256"):
            raise GuiMiddlewareError("ACTIVE_DRAFT_UNAVAILABLE", "当前任务没有可编辑的 Active Draft。", recoverable=True)
        return snapshot, str(active["artifact_id"]), str(active["sha256"])

    @staticmethod
    def _project(record: dict[str, Any] | None, artifact_id: str, sha256: str) -> dict[str, Any]:
        if not record:
            return {"workspace": None}
        value = dict(record["editor_workspace_draft"])
        value["stale_base"] = value.get("base_artifact_id") != artifact_id or value.get("base_sha256") != sha256
        return {"workspace": value}

    def get(self, story_id: str, timeline_id: str, task_id: str) -> dict[str, Any]:
        _, artifact_id, sha256 = self._authority(story_id, timeline_id, task_id)
        return self._project(self.store.load(story_id=story_id, timeline_id=timeline_id, task_id=task_id), artifact_id, sha256)

    def save(self, story_id: str, timeline_id: str, task_id: str, **request: Any) -> dict[str, Any]:
        _, artifact_id, sha256 = self._authority(story_id, timeline_id, task_id)
        existing = self.store.load(story_id=story_id, timeline_id=timeline_id, task_id=task_id)
        stale = request["base_artifact_id"] != artifact_id or request["base_sha256"] != sha256
        if stale and not existing:
            raise GuiMiddlewareError("WORKSPACE_BASE_STALE", "不能用过期基稿创建新的编辑工作区。", recoverable=True)
        saved = self.store.save(
            story_id=story_id,
            timeline_id=timeline_id,
            task_id=task_id,
            stale_base=stale,
            **request,
        )
        return self._project(saved, artifact_id, sha256)

    def discard(self, story_id: str, timeline_id: str, task_id: str, *, expected_workspace_revision: int) -> dict[str, Any]:
        self._authority(story_id, timeline_id, task_id)
        self.store.delete(
            story_id=story_id,
            timeline_id=timeline_id,
            task_id=task_id,
            expected_workspace_revision=expected_workspace_revision,
        )
        return {"workspace": None}

    def submit(self, **request: Any) -> dict[str, Any]:
        story_id = request["story_id"]
        timeline_id = request["timeline_id"]
        task_id = request["task_id"]
        _, artifact_id, sha256 = self._authority(story_id, timeline_id, task_id)
        stale = request["base_artifact_id"] != artifact_id or request["base_draft_sha256"] != sha256
        return self.store.submit(
            story_id=story_id,
            timeline_id=timeline_id,
            task_id=task_id,
            base_artifact_id=request["base_artifact_id"],
            base_sha256=request["base_draft_sha256"],
            editor_content=request["edited_content"],
            stale_base=stale,
            dispatch=lambda: self.commands.submit_author_edit(**request),
        )
