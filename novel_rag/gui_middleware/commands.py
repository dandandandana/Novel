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
    def __init__(
        self,
        library_root: Path,
        runtime_service: Any,
        *,
        receipt_root: Path | None = None,
        formal_outline_query: Callable[[str, str], Mapping[str, Any]] | None = None,
    ) -> None:
        self.library_root = library_root.resolve()
        self.runtime_service = runtime_service
        self.formal_outline_query = formal_outline_query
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
        validate: Callable[[], Any] | None = None,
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
            if validate is not None:
                validate()
        else:
            if validate is not None:
                validate()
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
    def _outline_document(row: Any, *, wrapped: bool = False) -> Mapping[str, Any] | None:
        if wrapped:
            row = row.get("document") if isinstance(row, Mapping) else None
        return row if isinstance(row, Mapping) else None

    @staticmethod
    def _outline_identity(document: Mapping[str, Any], level: str) -> dict[str, str] | None:
        if document.get("level") != level:
            return None
        values = {
            "level": level,
            "document_id": document.get("document_id"),
            "document_key": document.get("document_key"),
            "version": document.get("version"),
            "document_sha256": document.get("document_sha256"),
        }
        if any(not isinstance(value, str) or not value for key, value in values.items() if key != "level"):
            return None
        return {key: str(value) for key, value in values.items()}

    @classmethod
    def _build_outline_binding(
        cls,
        formal: Mapping[str, Any],
        *,
        expected_token: str,
        volume: int,
        chapter: int,
        scene: int | None,
    ) -> dict[str, Any]:
        hierarchy = formal.get("hierarchy")
        if not isinstance(hierarchy, Mapping):
            raise GuiMiddlewareError(
                "OUTLINE_BINDING_UNAVAILABLE",
                "Formal Outline hierarchy is unavailable.",
                recoverable=True,
            )

        series_rows = hierarchy.get("series")
        if not isinstance(series_rows, list) or len(series_rows) != 1:
            raise GuiMiddlewareError(
                "OUTLINE_STACK_INCOMPLETE",
                "Formal Outline must contain exactly one series document.",
                recoverable=True,
            )
        series = cls._outline_document(series_rows[0])

        volume_rows = hierarchy.get("volumes")
        if not isinstance(volume_rows, list):
            raise GuiMiddlewareError(
                "OUTLINE_STACK_INCOMPLETE",
                "Formal Outline target volume is missing.",
                recoverable=True,
            )
        matching_volumes = []
        for row in volume_rows:
            document = cls._outline_document(row, wrapped=True)
            coordinate = document.get("coordinate") if document else None
            if isinstance(coordinate, Mapping) and coordinate.get("volume") == volume:
                matching_volumes.append(row)
        if not matching_volumes:
            orphan_chapters = hierarchy.get("orphan_chapters")
            if isinstance(orphan_chapters, list) and any(
                isinstance(row, Mapping)
                and isinstance(row.get("document"), Mapping)
                and isinstance(row["document"].get("coordinate"), Mapping)
                and row["document"]["coordinate"].get("volume") == volume
                and row["document"]["coordinate"].get("chapter") == chapter
                for row in orphan_chapters
            ):
                raise GuiMiddlewareError(
                    "OUTLINE_STACK_INCOMPLETE",
                    "Formal Outline target chapter is not attached to a volume.",
                    recoverable=True,
                )
            raise GuiMiddlewareError(
                "OUTLINE_TARGET_NOT_FOUND",
                "Formal Outline target volume was not found.",
                recoverable=True,
            )
        if len(matching_volumes) != 1:
            raise GuiMiddlewareError(
                "OUTLINE_STACK_INCOMPLETE",
                "Formal Outline target volume is ambiguous.",
                recoverable=True,
            )
        volume_row = matching_volumes[0]
        volume_document = cls._outline_document(volume_row, wrapped=True)

        chapter_rows = volume_row.get("chapters") if isinstance(volume_row, Mapping) else None
        if not isinstance(chapter_rows, list):
            raise GuiMiddlewareError(
                "OUTLINE_STACK_INCOMPLETE",
                "Formal Outline target volume has no chapter projection.",
                recoverable=True,
            )
        matching_chapters = []
        for row in chapter_rows:
            document = cls._outline_document(row, wrapped=True)
            coordinate = document.get("coordinate") if document else None
            if (
                isinstance(coordinate, Mapping)
                and coordinate.get("volume") == volume
                and coordinate.get("chapter") == chapter
            ):
                matching_chapters.append(row)
        if not matching_chapters:
            orphan_chapters = hierarchy.get("orphan_chapters")
            if isinstance(orphan_chapters, list) and any(
                isinstance(row, Mapping)
                and isinstance(row.get("document"), Mapping)
                and isinstance(row["document"].get("coordinate"), Mapping)
                and row["document"]["coordinate"].get("volume") == volume
                and row["document"]["coordinate"].get("chapter") == chapter
                for row in orphan_chapters
            ):
                raise GuiMiddlewareError(
                    "OUTLINE_STACK_INCOMPLETE",
                    "Formal Outline target chapter is not attached to the volume.",
                    recoverable=True,
                )
            raise GuiMiddlewareError(
                "OUTLINE_TARGET_NOT_FOUND",
                "Formal Outline target chapter was not found.",
                recoverable=True,
            )
        if len(matching_chapters) != 1:
            raise GuiMiddlewareError(
                "OUTLINE_STACK_INCOMPLETE",
                "Formal Outline target chapter is ambiguous.",
                recoverable=True,
            )
        chapter_row = matching_chapters[0]
        chapter_document = cls._outline_document(chapter_row, wrapped=True)

        documents = [
            cls._outline_identity(series, "series") if series is not None else None,
            cls._outline_identity(volume_document, "volume") if volume_document is not None else None,
            cls._outline_identity(chapter_document, "chapter") if chapter_document is not None else None,
        ]
        if any(document is None for document in documents):
            raise GuiMiddlewareError(
                "OUTLINE_STACK_INCOMPLETE",
                "Formal Outline target stack is missing a document identity.",
                recoverable=True,
            )

        if scene is not None:
            scene_rows = chapter_row.get("scenes") if isinstance(chapter_row, Mapping) else None
            if not isinstance(scene_rows, list):
                raise GuiMiddlewareError(
                    "OUTLINE_STACK_INCOMPLETE",
                    "Formal Outline target chapter has no scene projection.",
                    recoverable=True,
                )
            matching_scenes = []
            for row in scene_rows:
                document = cls._outline_document(row)
                coordinate = document.get("coordinate") if document else None
                if (
                    isinstance(coordinate, Mapping)
                    and coordinate.get("volume") == volume
                    and coordinate.get("chapter") == chapter
                    and coordinate.get("scene") == scene
                ):
                    matching_scenes.append(row)
            if not matching_scenes:
                orphan_scenes = hierarchy.get("orphan_scenes")
                if isinstance(orphan_scenes, list) and any(
                    isinstance(row, Mapping)
                    and isinstance(row.get("coordinate"), Mapping)
                    and row["coordinate"].get("volume") == volume
                    and row["coordinate"].get("chapter") == chapter
                    and row["coordinate"].get("scene") == scene
                    for row in orphan_scenes
                ):
                    raise GuiMiddlewareError(
                        "OUTLINE_STACK_INCOMPLETE",
                        "Formal Outline target scene is not attached to the chapter.",
                        recoverable=True,
                    )
                raise GuiMiddlewareError(
                    "OUTLINE_TARGET_NOT_FOUND",
                    "Formal Outline target scene was not found.",
                    recoverable=True,
                )
            if len(matching_scenes) != 1:
                raise GuiMiddlewareError(
                    "OUTLINE_STACK_INCOMPLETE",
                    "Formal Outline target scene is ambiguous.",
                    recoverable=True,
                )
            scene_document = cls._outline_document(matching_scenes[0])
            identity = cls._outline_identity(scene_document, "scene") if scene_document is not None else None
            if identity is None:
                raise GuiMiddlewareError(
                    "OUTLINE_STACK_INCOMPLETE",
                    "Formal Outline target scene is missing a document identity.",
                    recoverable=True,
                )
            documents.append(identity)

        return {
            "outline_snapshot_token": expected_token,
            "target": {"volume": volume, "chapter": chapter, "scene": scene},
            "documents": documents,
        }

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

    def start_chapter(
        self,
        *,
        command_id: str,
        story_id: str,
        timeline_id: str,
        volume: int,
        chapter: int,
        expected_outline_snapshot_token: str,
        task_id: str,
        scene: int | None = None,
    ) -> dict[str, Any]:
        client_request = {
            "story_id": story_id,
            "timeline_id": timeline_id,
            "volume": volume,
            "chapter": chapter,
            "expected_outline_snapshot_token": expected_outline_snapshot_token,
            "task_id": task_id,
            "scene": scene,
        }
        binding: dict[str, Any] = {}

        def validate() -> None:
            self.scope.timeline(story_id, timeline_id)
            active = self.runtime_service.active_task(
                story_id=story_id,
                timeline_id=timeline_id,
                volume=volume,
                chapter=chapter,
                scene=scene,
            )["active_task"]
            if active.get("task_id"):
                raise GuiMiddlewareError(
                    "ACTIVE_TASK_EXISTS",
                    "The target chapter already has an active task.",
                    details={"active_task_id": active["task_id"]},
                    recoverable=True,
                )
            if self.formal_outline_query is None:
                raise GuiMiddlewareError(
                    "OUTLINE_BINDING_UNAVAILABLE",
                    "Formal Outline query is not configured.",
                    recoverable=True,
                )
            try:
                formal = self.formal_outline_query(story_id, timeline_id)
            except GuiMiddlewareError:
                raise
            except Exception as exc:
                raise GuiMiddlewareError(
                    "OUTLINE_BINDING_UNAVAILABLE",
                    "Formal Outline query failed.",
                    recoverable=True,
                ) from exc
            if not isinstance(formal, Mapping):
                raise GuiMiddlewareError(
                    "OUTLINE_BINDING_UNAVAILABLE",
                    "Formal Outline query returned an invalid view.",
                    recoverable=True,
                )
            current_token = formal.get("outline_snapshot_token")
            if not isinstance(current_token, str) or not current_token:
                raise GuiMiddlewareError(
                    "OUTLINE_BINDING_UNAVAILABLE",
                    "Formal Outline snapshot token is unavailable.",
                    recoverable=True,
                )
            if current_token != expected_outline_snapshot_token:
                raise GuiMiddlewareError(
                    "OUTLINE_FORMAL_STALE",
                    "Formal Outline changed before chapter generation started.",
                    recoverable=True,
                )
            binding.update(
                self._build_outline_binding(
                    formal,
                    expected_token=current_token,
                    volume=volume,
                    chapter=chapter,
                    scene=scene,
                )
            )

        runtime_request = {
            **client_request,
            "task_type": "chapter_generation",
            "outline_binding": binding,
        }
        return self._execute(
            command_id=command_id,
            command_type="start_chapter",
            request=client_request,
            validate=validate,
            dispatch=lambda: self.runtime_service.start(runtime_request),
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
        active = self.runtime_service.active_draft(task_id, story_id=story_id)["reference"]
        if active.get("sha256") != draft_sha256:
            raise GuiMiddlewareError("REVISION_AUTHORIZATION_STALE", "revision authorization does not bind the active draft", recoverable=True)
        self.scope.exact_hash(story_id, timeline_id, task_id, "revision_plan", revision_plan_sha256, stale_code="REVISION_AUTHORIZATION_STALE")
        request = {"story_id": story_id, "timeline_id": timeline_id, "task_id": task_id, "snapshot_token": snapshot_token, "draft_sha256": draft_sha256, "revision_plan_sha256": revision_plan_sha256, "authorized_action_ids": list(authorized_action_ids)}
        return self._execute(
            command_id=command_id, command_type="authorize_revision", request=request,
            dispatch=lambda: self.runtime_service.authorize_revision(task_id, authorized_action_ids=authorized_action_ids, story_id=story_id),
            reconcile=lambda _: self.runtime_service.snapshot(task_id, story_id=story_id),
        )

    def approve_draft(
        self, *, command_id: str, story_id: str, timeline_id: str, task_id: str,
        snapshot_token: str, draft_sha256: str,
    ) -> dict[str, Any]:
        self._active_task(story_id, timeline_id, task_id)
        current = self.runtime_service.snapshot(task_id, story_id=story_id)["runtime_snapshot"]
        require_current_snapshot(current, snapshot_token)
        self._require_capability(current, "approve_draft")
        active = self.runtime_service.active_draft(task_id, story_id=story_id)["reference"]
        if active.get("sha256") != draft_sha256:
            raise GuiMiddlewareError("APPROVAL_STALE", "approval hash does not match the active audited draft", recoverable=True)
        request = {"story_id": story_id, "timeline_id": timeline_id, "task_id": task_id, "snapshot_token": snapshot_token, "draft_sha256": draft_sha256}

        def dispatch() -> Mapping[str, Any]:
            approval = self.runtime_service.approve(task_id, draft_sha256=draft_sha256, story_id=story_id)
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

    def submit_author_edit(
        self, *, command_id: str, story_id: str, timeline_id: str, task_id: str,
        expected_snapshot_token: str, base_artifact_id: str, base_draft_sha256: str,
        edited_content: str,
    ) -> dict[str, Any]:
        self._active_task(story_id, timeline_id, task_id)
        current = self.runtime_service.snapshot(task_id, story_id=story_id)["runtime_snapshot"]
        require_current_snapshot(current, expected_snapshot_token)
        self._require_capability(current, "submit_author_edit")
        request = {
            "story_id": story_id, "timeline_id": timeline_id, "task_id": task_id,
            "command_id": command_id, "expected_snapshot_token": expected_snapshot_token,
            "base_artifact_id": base_artifact_id, "base_draft_sha256": base_draft_sha256,
            "edited_content": edited_content,
        }

        def dispatch() -> Mapping[str, Any]:
            return self.runtime_service.submit_author_edit(
                task_id, command_id=command_id, expected_snapshot_token=expected_snapshot_token,
                base_artifact_id=base_artifact_id, base_draft_sha256=base_draft_sha256,
                edited_content=edited_content, story_id=story_id, timeline_id=timeline_id,
            )

        return self._execute(
            command_id=command_id, command_type="submit_author_edit", request=request,
            dispatch=dispatch, reconcile=lambda _: dispatch(),
        )
