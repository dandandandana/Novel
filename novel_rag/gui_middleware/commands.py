from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

import yaml

from .errors import GuiMiddlewareError
from .scope_guard import ScopeGuard
from .snapshot import require_current_snapshot


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _stable(value: Mapping[str, Any]) -> str:
    return json.dumps(dict(value), ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


class CommandReceiptStore:
    """A deduplication receipt, never a Runtime or Writeback journal."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def _path(self, command_id: str) -> Path:
        ScopeGuard.logical_id(command_id, "command_id")
        return self.root / f"{command_id}.yaml"

    def load(self, command_id: str) -> dict[str, Any] | None:
        path = self._path(command_id)
        if not path.is_file():
            return None
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
        return dict(value.get("command_receipt", {})) if isinstance(value, Mapping) else None

    def save(self, receipt: Mapping[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        target = self._path(str(receipt["command_id"]))
        payload = yaml.safe_dump({"command_receipt": dict(receipt)}, allow_unicode=True, sort_keys=False).encode("utf-8")
        handle, name = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=self.root)
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, target)
        finally:
            if os.path.exists(name):
                os.unlink(name)


class GuiCommandGateway:
    def __init__(self, library_root: Path, runtime_service: Any, *, receipt_root: Path | None = None) -> None:
        self.library_root = library_root.resolve()
        self.runtime_service = runtime_service
        self.scope = ScopeGuard(self.library_root)
        self.receipts = CommandReceiptStore(receipt_root or (self.library_root / "runtime" / "gui-command-receipts"))

    def _execute(
        self,
        *,
        command_id: str,
        command_type: str,
        request: Mapping[str, Any],
        dispatch: Callable[[], Mapping[str, Any]],
        reconcile: Callable[[Mapping[str, Any]], Mapping[str, Any]],
    ) -> dict[str, Any]:
        request_hash = hashlib.sha256(_stable(request).encode("utf-8")).hexdigest()
        existing = self.receipts.load(command_id)
        if existing:
            if existing.get("request_hash") != request_hash:
                raise GuiMiddlewareError("COMMAND_ID_REUSE_CONFLICT", "同一 command_id 被用于不同请求。")
            if existing.get("dispatch_state") == "resolved":
                return {"command_receipt": existing, "deduplicated": True}
            if existing.get("dispatch_state") == "dispatched":
                result = dict(reconcile(existing))
                existing.update({"dispatch_state": "resolved", "result": result, "updated_at": _now(), "reconciled": True})
                self.receipts.save(existing)
                return {"command_receipt": existing, "deduplicated": True}
            receipt = existing
        else:
            receipt = {
                "schema_version": "gui-command-receipt-v1.0",
                "command_id": command_id,
                "request_hash": request_hash,
                "story_id": request.get("story_id"),
                "timeline_id": request.get("timeline_id"),
                "task_id": request.get("task_id"),
                "command_type": command_type,
                "dispatch_state": "accepted",
                "runtime_operation_id": None,
                "created_at": _now(),
                "updated_at": _now(),
            }
            self.receipts.save(receipt)
        receipt.update({"dispatch_state": "dispatched", "updated_at": _now()})
        self.receipts.save(receipt)
        result = dict(dispatch())
        operation = result.get("runtime_result", {}) if isinstance(result.get("runtime_result"), Mapping) else {}
        receipt.update({
            "dispatch_state": "resolved",
            "runtime_operation_id": operation.get("transaction_id") or operation.get("approval_id") or operation.get("task_id"),
            "result": result,
            "updated_at": _now(),
        })
        self.receipts.save(receipt)
        return {"command_receipt": receipt, "deduplicated": False}

    @staticmethod
    def _require_capability(snapshot: Mapping[str, Any], command: str) -> None:
        row = next((item for item in snapshot.get("capabilities", []) if item.get("command") == command), None)
        if not isinstance(row, Mapping) or row.get("available") is not True:
            raise GuiMiddlewareError("COMMAND_NOT_AVAILABLE", "Runtime 当前不允许此操作。", recoverable=True)

    def _active_task(self, story_id: str, timeline_id: str, task_id: str) -> dict[str, Any]:
        task = self.scope.task(story_id, timeline_id, task_id)
        identity = task["identity"]
        active = self.runtime_service.active_task(
            story_id=story_id,
            timeline_id=timeline_id,
            volume=identity.get("volume"),
            chapter=identity.get("chapter"),
            scene=identity.get("scene"),
        )["active_task"]
        if active.get("task_id") != task_id:
            raise GuiMiddlewareError("HISTORICAL_TASK_COMMAND_FORBIDDEN", "只能对当前活动任务执行修改操作。")
        return task

    def start_chapter(self, *, command_id: str, story_id: str, timeline_id: str, volume: int, chapter: int, task_id: str, scene: int | None = None) -> dict[str, Any]:
        self.scope.timeline(story_id, timeline_id)
        active = self.runtime_service.active_task(story_id=story_id, timeline_id=timeline_id, volume=volume, chapter=chapter, scene=scene)["active_task"]
        if active.get("task_id"):
            raise GuiMiddlewareError("ACTIVE_TASK_EXISTS", "当前章节已有活动任务。", details={"active_task_id": active["task_id"]})
        request = {"story_id": story_id, "timeline_id": timeline_id, "volume": volume, "chapter": chapter, "scene": scene, "task_id": task_id, "task_type": "chapter_generation"}
        return self._execute(
            command_id=command_id, command_type="start_chapter", request=request,
            dispatch=lambda: self.runtime_service.start(request),
            reconcile=lambda _: self.runtime_service.snapshot(task_id, story_id=story_id),
        )

    def resume_task(self, *, command_id: str, story_id: str, timeline_id: str, task_id: str) -> dict[str, Any]:
        self._active_task(story_id, timeline_id, task_id)
        request = {"story_id": story_id, "timeline_id": timeline_id, "task_id": task_id}
        return self._execute(command_id=command_id, command_type="resume_task", request=request, dispatch=lambda: self.runtime_service.resume(task_id, story_id=story_id), reconcile=lambda _: self.runtime_service.snapshot(task_id, story_id=story_id))

    def cancel_task(self, *, command_id: str, story_id: str, timeline_id: str, task_id: str) -> dict[str, Any]:
        self._active_task(story_id, timeline_id, task_id)
        request = {"story_id": story_id, "timeline_id": timeline_id, "task_id": task_id}
        return self._execute(command_id=command_id, command_type="cancel_task", request=request, dispatch=lambda: self.runtime_service.cancel(task_id, story_id=story_id), reconcile=lambda _: self.runtime_service.snapshot(task_id, story_id=story_id))

    def retry_task(self, *, command_id: str, story_id: str, timeline_id: str, task_id: str, stage: str) -> dict[str, Any]:
        self._active_task(story_id, timeline_id, task_id)
        snapshot = self.runtime_service.snapshot(task_id, story_id=story_id)["runtime_snapshot"]
        self._require_capability(snapshot, "retry_task")
        request = {"story_id": story_id, "timeline_id": timeline_id, "task_id": task_id, "stage": stage}
        return self._execute(command_id=command_id, command_type="retry_task", request=request, dispatch=lambda: self.runtime_service.retry(task_id, stage=stage, story_id=story_id), reconcile=lambda _: self.runtime_service.snapshot(task_id, story_id=story_id))

    def authorize_revision(
        self, *, command_id: str, story_id: str, timeline_id: str, task_id: str,
        snapshot_token: str, draft_sha256: str, revision_plan_sha256: str, authorized_action_ids: list[str],
    ) -> dict[str, Any]:
        self._active_task(story_id, timeline_id, task_id)
        current = self.runtime_service.snapshot(task_id, story_id=story_id)["runtime_snapshot"]
        require_current_snapshot(current, snapshot_token)
        self._require_capability(current, "authorize_revision")
        self.scope.exact_hash(story_id, timeline_id, task_id, "rendered_draft", draft_sha256, stale_code="REVISION_AUTHORIZATION_STALE")
        self.scope.exact_hash(story_id, timeline_id, task_id, "revision_plan", revision_plan_sha256, stale_code="REVISION_AUTHORIZATION_STALE")
        request = {"story_id": story_id, "timeline_id": timeline_id, "task_id": task_id, "snapshot_token": snapshot_token, "draft_sha256": draft_sha256, "revision_plan_sha256": revision_plan_sha256, "authorized_action_ids": list(authorized_action_ids)}
        return self._execute(
            command_id=command_id, command_type="authorize_revision", request=request,
            dispatch=lambda: self.runtime_service.authorize_revision(task_id, authorized_action_ids=authorized_action_ids, story_id=story_id),
            reconcile=lambda _: self.runtime_service.snapshot(task_id, story_id=story_id),
        )

    def approve_draft(
        self, *, command_id: str, story_id: str, timeline_id: str, task_id: str,
        snapshot_token: str, revised_draft_sha256: str,
    ) -> dict[str, Any]:
        self._active_task(story_id, timeline_id, task_id)
        current = self.runtime_service.snapshot(task_id, story_id=story_id)["runtime_snapshot"]
        require_current_snapshot(current, snapshot_token)
        self._require_capability(current, "approve_draft")
        self.scope.exact_hash(story_id, timeline_id, task_id, "revised_draft", revised_draft_sha256, stale_code="APPROVAL_STALE")
        request = {"story_id": story_id, "timeline_id": timeline_id, "task_id": task_id, "snapshot_token": snapshot_token, "revised_draft_sha256": revised_draft_sha256}

        def dispatch() -> Mapping[str, Any]:
            approval = self.runtime_service.approve(task_id, draft_sha256=revised_draft_sha256, story_id=story_id)
            writeback = self.runtime_service.writeback(task_id, story_id=story_id)
            return {"approval": approval, "runtime_result": writeback.get("runtime_result", writeback)}

        def reconcile(_: Mapping[str, Any]) -> Mapping[str, Any]:
            snapshot = self.runtime_service.snapshot(task_id, story_id=story_id)["runtime_snapshot"]
            if "approval" not in snapshot.get("artifact_identities", {}):
                raise GuiMiddlewareError("COMMAND_RECONCILIATION_REQUIRED", "无法确认批准是否已执行，请查看开发者诊断。")
            if snapshot.get("state") != "WRITEBACK_COMMITTED":
                return self.runtime_service.writeback(task_id, story_id=story_id)
            return {"runtime_snapshot": snapshot}

        return self._execute(command_id=command_id, command_type="approve_draft", request=request, dispatch=dispatch, reconcile=reconcile)

