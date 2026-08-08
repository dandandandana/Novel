from __future__ import annotations

import copy
import hashlib
import math
import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Protocol, Sequence

import yaml

from novel_rag.file_lock import LockConflict, advisory_lock
from novel_rag.outline import (
    OutlineConflictError,
    OutlineError,
    formal_document_sha256,
    get_formal_outline_documents,
    import_outline_documents,
)
from novel_rag.layout import story_runtime_root
from novel_rag.proposal_execution.contracts import (
    ProposalExecutionContext,
    ProposalExecutionFailure,
    ProposalSource,
)
from novel_rag.upload_intake import UploadIntakeError, UploadIntakeService

from .commands import OutlineCommands
from .contracts import (
    OUTLINE_IMPORT_SCHEMA_VERSION,
    TERMINAL_STATES,
    OutlineImportState,
    OutlineMiddlewareError,
    OutlineScope,
    sha256_value,
    snapshot_token,
)
from .presentation import present_plan_preview, present_snapshot
from .planning import OutlinePlanBuilder
from .queries import OutlineQueries


class OutlineProposalExecutor(Protocol):
    def execute(
        self,
        source: ProposalSource,
        context: ProposalExecutionContext,
    ) -> Mapping[str, Any]: ...


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class OutlineApplicationService:
    """Owns editable import interaction; Outline Core owns every publication decision."""

    def __init__(
        self,
        library_root: Path,
        index_root: Path,
        *,
        workspace_root: Path | None = None,
        upload_intake: UploadIntakeService | None = None,
        proposal_executor: OutlineProposalExecutor | None = None,
        logical_model_profile: str = "balanced",
        analysis_timeout_seconds: float = 240.0,
        analysis_grace_seconds: float = 5.0,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.library_root = library_root.resolve()
        self.index_root = index_root.resolve()
        self.workspace_root = (workspace_root or self.library_root.parent).resolve()
        self.upload_intake = upload_intake or UploadIntakeService(self.library_root)
        if proposal_executor is not None and not callable(getattr(proposal_executor, "execute", None)):
            raise TypeError("proposal_executor must provide execute(source, context)")
        if not isinstance(logical_model_profile, str) or not logical_model_profile.strip():
            raise ValueError("logical_model_profile must be a non-empty string")
        for name, value in (
            ("analysis_timeout_seconds", analysis_timeout_seconds),
            ("analysis_grace_seconds", analysis_grace_seconds),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(float(value))
                or value < 0
            ):
                raise ValueError(f"{name} must be a finite non-negative number")
        self.proposal_executor = proposal_executor
        self.logical_model_profile = logical_model_profile.strip()
        self.analysis_timeout_seconds = float(analysis_timeout_seconds)
        self.analysis_grace_seconds = float(analysis_grace_seconds)
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self.owner_instance_id = "outline-service-" + uuid.uuid4().hex
        self.plan_builder = OutlinePlanBuilder(self.library_root)
        self.commands = OutlineCommands(self)
        self.queries = OutlineQueries(self)

    def resolve_scope(self, value: Mapping[str, Any] | OutlineScope) -> OutlineScope:
        raw = value.as_dict() if isinstance(value, OutlineScope) else value
        try:
            resolved = self.upload_intake.validate_scope(raw)
        except UploadIntakeError as exc:
            raise OutlineMiddlewareError("OUTLINE_SCOPE_INVALID", str(exc)) from exc
        if resolved.kind != "story":
            raise OutlineMiddlewareError("OUTLINE_SCOPE_INVALID", "Outline imports require a story scope.")
        return OutlineScope(resolved.kind, resolved.story_id, resolved.timeline_id)

    def create_outline_upload(
        self,
        *,
        command_id: str,
        target_scope: Mapping[str, Any],
        original_filename: str,
        media_type: str,
        content: bytes,
    ) -> dict[str, Any]:
        scope = self.resolve_scope(target_scope)
        try:
            receipt = self.upload_intake.create_upload(
                command_id=command_id,
                target_scope=scope.as_dict(),
                upload_intent="outline_import",
                original_filename=original_filename,
                media_type=media_type,
                content=content,
            )
        except UploadIntakeError as exc:
            raise OutlineMiddlewareError(exc.code, str(exc)) from exc
        import_id = "oi-" + sha256_value({"command_id": command_id})[:24]
        root = self._root(scope, import_id)
        request = {"receipt": receipt, "operation": "create_outline_upload"}
        with self._lock(root):
            prior = self._existing_command(root, command_id, request)
            if prior is not None:
                return prior
            if (root / "snapshot.yaml").is_file():
                raise OutlineMiddlewareError("COMMAND_ID_REUSE_CONFLICT", "Outline import identity already exists.")
            snapshot = {
                "schema_version": OUTLINE_IMPORT_SCHEMA_VERSION,
                "import_id": import_id,
                "target_scope": scope.as_dict(),
                "state": OutlineImportState.STAGED.value,
                "source_kind": "upload",
                "formal_outline_snapshot_token": None,
                "upload": receipt,
                "source_upload_id": receipt["upload_id"],
                "source_upload_sha256": receipt["upload_sha256"],
                "active_call_id": None,
                "analysis_deadline_at": None,
                "proposal_sha256": None,
                "validation_sha256": None,
                "plan_sha256": None,
                "preview_sha256": None,
                "verification_sha256": None,
                "production_effect": "verified_unchanged",
                "created_at": _now(),
                "updated_at": _now(),
                "last_error": None,
            }
            self._save_snapshot(root, snapshot)
            result = self._snapshot_view(snapshot)
            self._save_command(root, command_id, request, result)
            return result

    def get_formal_outline(self, scope: OutlineScope) -> dict[str, Any]:
        scope = self.resolve_scope(scope)
        documents = get_formal_outline_documents(
            self.library_root,
            self.index_root,
            story_id=scope.story_id,
            timeline_id=scope.timeline_id,
            workspace_root=self.workspace_root,
        )
        document_views = [self._formal_document_view(document) for document in documents]
        by_level = {
            level: [row for row in document_views if row["level"] == level]
            for level in ("series", "volume", "chapter", "scene")
        }
        volumes = []
        for volume in by_level["volume"]:
            volume_number = volume["coordinate"].get("volume")
            chapters = []
            for chapter in by_level["chapter"]:
                coordinate = chapter["coordinate"]
                if coordinate.get("volume") != volume_number:
                    continue
                chapter_number = coordinate.get("chapter")
                scenes = [
                    scene for scene in by_level["scene"]
                    if scene["coordinate"].get("volume") == volume_number
                    and scene["coordinate"].get("chapter") == chapter_number
                ]
                chapters.append({"document": chapter, "scenes": scenes})
            volumes.append({"document": volume, "chapters": chapters})
        covered_chapters = {
            row["document"]["document_id"]
            for volume in volumes for row in volume["chapters"]
        }
        orphan_chapters = [
            {"document": chapter, "scenes": [
                scene for scene in by_level["scene"]
                if scene["coordinate"].get("volume") == chapter["coordinate"].get("volume")
                and scene["coordinate"].get("chapter") == chapter["coordinate"].get("chapter")
            ]}
            for chapter in by_level["chapter"] if chapter["document_id"] not in covered_chapters
        ]
        covered_scenes = {
            scene["document_id"]
            for volume in volumes for chapter in volume["chapters"] for scene in chapter["scenes"]
        } | {
            scene["document_id"] for chapter in orphan_chapters for scene in chapter["scenes"]
        }
        orphan_scenes = [scene for scene in by_level["scene"] if scene["document_id"] not in covered_scenes]
        identity_material = [{
            "document_id": row["document_id"],
            "document_key": row["document_key"],
            "version": row["version"],
            "document_sha256": row["document_sha256"],
        } for row in document_views]
        outline_token = sha256_value({"scope": scope.as_dict(), "documents": identity_material})
        actions = []
        if document_views:
            actions.append({
                "command": "create_outline_edit_proposal",
                "label": "作为 Proposal 编辑",
                "description": "基于当前正式大纲创建可编辑建议，不直接修改正式文件",
                "danger_level": "normal",
                "enabled": True,
            })
        return {
            "schema_version": "formal-outline-read-v0.1",
            "target_scope": scope.as_dict(),
            "outline_snapshot_token": outline_token,
            "hierarchy": {
                "series": by_level["series"],
                "volumes": volumes,
                "orphan_chapters": orphan_chapters,
                "orphan_scenes": orphan_scenes,
            },
            "document_count": len(document_views),
            "actions": actions,
        }

    def create_outline_edit_proposal(
        self,
        *,
        command_id: str,
        scope: OutlineScope,
        expected_outline_snapshot_token: str,
    ) -> dict[str, Any]:
        scope = self.resolve_scope(scope)
        import_id = "oi-" + sha256_value({
            "operation": "create_outline_edit_proposal",
            "command_id": command_id,
            "scope": scope.as_dict(),
        })[:24]
        root = self._root(scope, import_id)
        request = {
            "operation": "create_outline_edit_proposal",
            "scope": scope.as_dict(),
            "expected_outline_snapshot_token": expected_outline_snapshot_token,
        }
        with self._lock(root):
            if (root / "snapshot.yaml").is_file():
                snapshot = self._read(root / "snapshot.yaml")
                prior = self._existing_command(root, command_id, request)
                if prior is not None:
                    self._refresh_formal_binding(root, snapshot, scope)
                    return self._snapshot_view(self._read(root / "snapshot.yaml"))
                raise OutlineMiddlewareError("COMMAND_ID_REUSE_CONFLICT", "Outline edit interaction already exists.")

            formal = self.get_formal_outline(scope)
            current_token = str(formal["outline_snapshot_token"])
            if current_token != expected_outline_snapshot_token:
                raise OutlineMiddlewareError("OUTLINE_FORMAL_STALE", "Formal Outline changed before the Proposal was created.")
            documents = get_formal_outline_documents(
                self.library_root,
                self.index_root,
                story_id=scope.story_id,
                timeline_id=scope.timeline_id,
                workspace_root=self.workspace_root,
            )
            if not documents:
                raise OutlineMiddlewareError("OUTLINE_FORMAL_EMPTY", "No formal Outline is available to edit.")
            source_bytes = yaml.safe_dump(
                {"formal_outline_snapshot_token": current_token, "documents": [self._formal_document_value(item) for item in documents]},
                allow_unicode=True,
                sort_keys=True,
            ).encode("utf-8")
            try:
                receipt = self.upload_intake.create_upload(
                    command_id="formal-" + sha256_value({"command_id": command_id, "scope": scope.as_dict()})[:48],
                    target_scope=scope.as_dict(),
                    upload_intent="outline_import",
                    original_filename=f"formal-outline-{current_token[:12]}.yaml",
                    media_type="application/yaml",
                    content=source_bytes,
                )
            except UploadIntakeError as exc:
                raise OutlineMiddlewareError(exc.code, str(exc)) from exc
            if self.get_formal_outline(scope)["outline_snapshot_token"] != current_token:
                raise OutlineMiddlewareError("OUTLINE_FORMAL_STALE", "Formal Outline changed while the Proposal was being created.")
            now = _now()
            snapshot = {
                "schema_version": OUTLINE_IMPORT_SCHEMA_VERSION,
                "import_id": import_id,
                "target_scope": scope.as_dict(),
                "state": OutlineImportState.PROPOSAL_READY.value,
                "source_kind": "formal_outline",
                "formal_outline_snapshot_token": current_token,
                "upload": receipt,
                "source_upload_id": receipt["upload_id"],
                "source_upload_sha256": receipt["upload_sha256"],
                "active_call_id": None,
                "analysis_deadline_at": None,
                "proposal_sha256": None,
                "validation_sha256": None,
                "plan_sha256": None,
                "preview_sha256": None,
                "verification_sha256": None,
                "production_effect": "verified_unchanged",
                "created_at": now,
                "updated_at": now,
                "last_error": None,
            }
            proposal = self._normalize_proposal(
                {"documents": [self._formal_proposal_document(item) for item in documents]},
                import_id=import_id,
                source_upload_id=str(receipt["upload_id"]),
                source_upload_sha256=str(receipt["upload_sha256"]),
            )
            self._set_proposal(root, snapshot, proposal)
            result = self._snapshot_view(snapshot)
            self._save_command(root, command_id, request, result)
            return result

    def analyze_outline_import(
        self,
        import_id: str,
        *,
        command_id: str,
        scope: OutlineScope,
        expected_snapshot_token: str | None = None,
    ) -> dict[str, Any]:
        return self._analyze_outline(
            import_id, command_id=command_id, scope=scope,
            operation="analyze_outline_import", expected_snapshot_token=expected_snapshot_token,
        )

    def retry_analysis(
        self,
        import_id: str,
        *,
        command_id: str,
        scope: OutlineScope,
        expected_snapshot_token: str | None = None,
    ) -> dict[str, Any]:
        """Retry one failed semantic Outline analysis with a fresh attempt."""

        return self._analyze_outline(
            import_id, command_id=command_id, scope=scope,
            operation="retry_analysis", expected_snapshot_token=expected_snapshot_token,
        )

    def _analyze_outline(
        self,
        import_id: str,
        *,
        command_id: str,
        scope: OutlineScope,
        operation: str,
        expected_snapshot_token: str | None,
    ) -> dict[str, Any]:
        if self.proposal_executor is None:
            raise OutlineMiddlewareError("OUTLINE_EXECUTOR_UNAVAILABLE", "No Outline proposal executor is configured.")
        scope = self.resolve_scope(scope)
        root, _ = self._load(import_id, scope)
        request_material = {
            "operation": operation,
            "import_id": import_id,
            "expected_snapshot_token": expected_snapshot_token,
        }

        with self._lock(root):
            snapshot = self._read(root / "snapshot.yaml")
            self._recover_expired(root, snapshot)
            snapshot = self._read(root / "snapshot.yaml")
            if expected_snapshot_token is not None and expected_snapshot_token != snapshot_token(snapshot):
                raise OutlineMiddlewareError(
                    "OUTLINE_SNAPSHOT_STALE",
                    "Outline analysis snapshot changed before claim.",
                )
            request = {
                **request_material,
                "source_upload_sha256": snapshot.get("source_upload_sha256"),
            }
            prior = self._existing_command(root, command_id, request)
            if prior is not None:
                return prior
            state = OutlineImportState(str(snapshot.get("state")))
            if state == OutlineImportState.ANALYZING:
                # A second command observes the existing attempt; it never pays
                # for another provider call.
                result = self._snapshot_view(snapshot)
                self._save_command(root, command_id, request, result)
                return result
            allowed_states = {
                "analyze_outline_import": {OutlineImportState.STAGED},
                "retry_analysis": {OutlineImportState.ANALYSIS_FAILED},
            }
            self._require_state(snapshot, allowed_states[operation])
            call_id = "call-" + uuid.uuid4().hex
            started_at = self._now()
            deadline_at = self._iso(started_at + timedelta(seconds=self.analysis_timeout_seconds))
            attempt = {
                "call_id": call_id,
                "command_id": command_id,
                "import_id": import_id,
                "owner_instance_id": self.owner_instance_id,
                "started_at": self._iso(started_at),
                "deadline_at": deadline_at,
                "finished_at": None,
                "status": "RUNNING",
                "failure_code": None,
                "raw_output_sha256": None,
                "semantic_result_sha256": None,
                "diagnostics_reference": None,
            }
            self._save_pending(root, command_id, request, call_id=call_id, deadline_at=deadline_at)
            self._save_attempt(root, attempt)
            snapshot.update({
                "state": OutlineImportState.ANALYZING.value,
                "active_call_id": call_id,
                "analysis_deadline_at": deadline_at,
                "last_error": None,
            })
            self._save_snapshot(root, snapshot)

        try:
            upload = self.upload_intake.resolve_upload(
                str(snapshot["source_upload_id"]),
                expected_scope=scope.as_dict(),
                expected_intent="outline_import",
                expected_sha256=str(snapshot["source_upload_sha256"]),
            )
            source = self._proposal_source(upload.receipt, upload.text(), scope)
            context = ProposalExecutionContext(
                import_id=import_id,
                command_id=command_id,
                call_id=call_id,
                scope_kind=scope.kind,
                story_id=scope.story_id,
                timeline_id=scope.timeline_id,
                intent="outline_import",
                logical_model_profile=self.logical_model_profile,
            )
            raw_proposal = self.proposal_executor.execute(source, context)
            proposal = self._validate_executor_result(
                raw_proposal,
                import_id=import_id,
                source_upload_id=str(snapshot["source_upload_id"]),
                source_upload_sha256=str(snapshot["source_upload_sha256"]),
            )
        except Exception as exc:
            return self._finalize_analysis(
                root,
                import_id,
                scope,
                command_id,
                request,
                call_id,
                failure=self._analysis_failure(exc, call_id),
            )
        return self._finalize_analysis(
            root,
            import_id,
            scope,
            command_id,
            request,
            call_id,
            proposal=proposal,
        )

    def _finalize_analysis(
        self,
        root: Path,
        import_id: str,
        scope: OutlineScope,
        command_id: str,
        request: Mapping[str, Any],
        call_id: str,
        *,
        proposal: Mapping[str, Any] | None = None,
        failure: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._lock(root):
            snapshot = self._read(root / "snapshot.yaml")
            if (
                snapshot.get("state") != OutlineImportState.ANALYZING.value
                or snapshot.get("active_call_id") != call_id
            ):
                self._mark_attempt_stale(root, call_id)
                return self._snapshot_view(snapshot)
            attempt = self._read_attempt(root, call_id)
            if proposal is not None:
                self._set_proposal(root, snapshot, proposal)
                snapshot = self._read(root / "snapshot.yaml")
                snapshot.update({"active_call_id": None, "analysis_deadline_at": None, "last_error": None})
                self._save_snapshot(root, snapshot)
                result = self._snapshot_view(snapshot)
                attempt.update({
                    "status": "SUCCEEDED",
                    "finished_at": self._now_iso(),
                    "semantic_result_sha256": sha256_value(proposal),
                })
            else:
                error = dict(failure or self._analysis_failure(None, call_id))
                snapshot.update({
                    "state": OutlineImportState.ANALYSIS_FAILED.value,
                    "active_call_id": None,
                    "analysis_deadline_at": None,
                    "last_error": error,
                })
                self._save_snapshot(root, snapshot)
                result = self._snapshot_view(snapshot)
                attempt.update({
                    "status": "FAILED",
                    "finished_at": self._now_iso(),
                    "failure_code": error.get("code"),
                    "diagnostics_reference": error.get("details", {}).get("diagnostics_id")
                    if isinstance(error.get("details"), Mapping) else None,
                })
            self._save_attempt(root, attempt)
            self._save_command(root, command_id, request, result, call_id=call_id)
            return result

    def _recover_expired(self, root: Path, snapshot: dict[str, Any]) -> bool:
        if snapshot.get("state") != OutlineImportState.ANALYZING.value:
            return False
        call_id = snapshot.get("active_call_id")
        deadline_value = snapshot.get("analysis_deadline_at")
        if not call_id or not deadline_value:
            return False
        try:
            deadline = self._parse_iso(str(deadline_value))
        except ValueError:
            return False
        if self._now() <= deadline + timedelta(seconds=self.analysis_grace_seconds):
            return False
        error = {
            "code": "ANALYSIS_INTERRUPTED",
            "message": "Outline analysis exceeded its deadline and was recovered safely.",
            "details": {},
        }
        snapshot.update({
            "state": OutlineImportState.ANALYSIS_FAILED.value,
            "active_call_id": None,
            "analysis_deadline_at": None,
            "last_error": error,
        })
        self._save_snapshot(root, snapshot)
        attempt = self._read_attempt(root, str(call_id))
        if attempt:
            attempt.update({
                "status": "FAILED",
                "failure_code": "ANALYSIS_INTERRUPTED",
                "finished_at": self._now_iso(),
            })
            self._save_attempt(root, attempt)
        result = self._snapshot_view(snapshot)
        self._reconcile_pending_attempt(root, str(call_id), result)
        return True

    @staticmethod
    def _analysis_failure(exc: Exception | None, call_id: str) -> dict[str, Any]:
        if isinstance(exc, ProposalExecutionFailure):
            details = {
                key: value for key, value in {
                    "diagnostics_id": exc.diagnostics_id,
                    "provider_error_category": exc.provider_error_category,
                    "timed_out": exc.timed_out,
                    "retryable": exc.retryable,
                }.items() if value is not None
            }
            return {"code": exc.code, "message": exc.safe_message, "details": details}
        if isinstance(exc, UploadIntakeError):
            return {"code": exc.code, "message": str(exc), "details": {}}
        if isinstance(exc, OutlineMiddlewareError):
            return exc.as_dict()
        if isinstance(exc, (OutlineError, OutlineConflictError)):
            return {
                "code": "OUTLINE_VALIDATION_FAILED",
                "message": "Outline proposal failed deterministic Core validation.",
                "details": {},
            }
        return {
            "code": "OUTLINE_ANALYSIS_FAILED",
            "message": "Outline analysis failed safely.",
            "details": {},
        }

    def _mark_attempt_stale(self, root: Path, call_id: str) -> None:
        attempt = self._read_attempt(root, call_id)
        if not attempt:
            return
        if attempt.get("status") in {"CANCELLED", "FAILED", "SUCCEEDED"}:
            return
        attempt.update({"status": "STALE", "finished_at": self._now_iso()})
        self._save_attempt(root, attempt)

    def _reconcile_pending_attempt(self, root: Path, call_id: str, result: Mapping[str, Any]) -> None:
        receipts_root = root / "command-receipts"
        if not receipts_root.is_dir():
            return
        for path in receipts_root.glob("*.yaml"):
            receipt = self._read(path)
            if receipt.get("status") != "accepted" or receipt.get("call_id") != call_id:
                continue
            receipt.update({
                "status": "completed",
                "result": dict(result),
                "completed_at": self._now_iso(),
            })
            self._write(path, receipt)

    @staticmethod
    def _proposal_source(receipt: Mapping[str, Any], text: str, scope: OutlineScope) -> ProposalSource:
        expected_scope = scope.as_dict()
        if dict(receipt.get("target_scope", {})) != expected_scope:
            raise OutlineMiddlewareError("OUTLINE_SOURCE_INVALID", "Outline upload scope identity is invalid.")
        if receipt.get("upload_intent") != "outline_import":
            raise OutlineMiddlewareError("OUTLINE_SOURCE_INVALID", "Outline upload intent identity is invalid.")
        required = (
            "upload_id", "safe_filename", "original_filename_display", "media_type",
            "size_bytes", "upload_sha256", "target_scope", "upload_intent",
        )
        if any(key not in receipt for key in required):
            raise OutlineMiddlewareError("OUTLINE_SOURCE_INVALID", "Outline upload receipt is incomplete.")
        return ProposalSource(
            upload_id=receipt["upload_id"],
            safe_filename=receipt["safe_filename"],
            original_filename_display=receipt["original_filename_display"],
            media_type=receipt["media_type"],
            size_bytes=receipt["size_bytes"],
            upload_sha256=receipt["upload_sha256"],
            target_scope=dict(receipt["target_scope"]),
            upload_intent=receipt["upload_intent"],
            text=text,
        )

    def _validate_executor_result(
        self,
        value: Mapping[str, Any],
        *,
        import_id: str,
        source_upload_id: str,
        source_upload_sha256: str,
    ) -> dict[str, Any]:
        if not isinstance(value, Mapping):
            raise OutlineMiddlewareError("OUTLINE_PROPOSAL_INVALID", "Outline executor result must be an object.")
        expected = {
            "schema_version": OUTLINE_IMPORT_SCHEMA_VERSION,
            "import_id": import_id,
            "source_upload_id": source_upload_id,
            "source_upload_sha256": source_upload_sha256,
        }
        for key, expected_value in expected.items():
            if value.get(key) != expected_value:
                raise OutlineMiddlewareError("OUTLINE_PROPOSAL_IDENTITY_INVALID", f"Outline proposal {key} is invalid.")
        return self._normalize_proposal(
            value,
            import_id=import_id,
            source_upload_id=source_upload_id,
            source_upload_sha256=source_upload_sha256,
        )

    def update_outline_proposal(
        self,
        import_id: str,
        proposal: Mapping[str, Any],
        *,
        command_id: str,
        scope: OutlineScope,
        expected_snapshot_token: str | None = None,
    ) -> dict[str, Any]:
        scope = self.resolve_scope(scope)
        root, _ = self._load(import_id, scope)
        with self._lock(root):
            snapshot = self._read(root / "snapshot.yaml")
            if expected_snapshot_token is not None:
                if expected_snapshot_token != snapshot_token(snapshot):
                    raise OutlineMiddlewareError(
                        "OUTLINE_SNAPSHOT_STALE",
                        "Outline proposal snapshot changed before the update.",
                    )
                proposal = self._merge_outline_editable_update(root, proposal)
            self._require_formal_current(root, snapshot, scope)
            normalized = self._normalize_proposal(
                proposal,
                import_id=import_id,
                source_upload_id=str(snapshot["source_upload_id"]),
                source_upload_sha256=str(snapshot["source_upload_sha256"]),
            )
            request = {"operation": "update_outline_proposal", "proposal_sha256": sha256_value(normalized)}
            prior = self._existing_command(root, command_id, request)
            if prior is not None:
                return prior
            self._require_state(snapshot, {
                OutlineImportState.PROPOSAL_READY,
                OutlineImportState.VALIDATION_FAILED,
                OutlineImportState.READY_FOR_CONFIRMATION,
            })
            self._set_proposal(root, snapshot, normalized)
            result = self._snapshot_view(snapshot)
            self._save_command(root, command_id, request, result)
            return result

    def validate_outline_proposal(
        self,
        import_id: str,
        *,
        command_id: str,
        scope: OutlineScope,
    ) -> dict[str, Any]:
        scope = self.resolve_scope(scope)
        root, _ = self._load(import_id, scope)
        with self._lock(root):
            snapshot = self._read(root / "snapshot.yaml")
            self._require_formal_current(root, snapshot, scope)
            request = {"operation": "validate_outline_proposal", "proposal_sha256": snapshot.get("proposal_sha256")}
            prior = self._existing_command(root, command_id, request)
            if prior is not None:
                return prior
            self._require_state(snapshot, {OutlineImportState.PROPOSAL_READY, OutlineImportState.VALIDATION_FAILED})
            snapshot["state"] = OutlineImportState.VALIDATING.value
            snapshot["last_error"] = None
            self._save_snapshot(root, snapshot)
            proposal = self._read(root / "proposal.yaml")
            try:
                upload = self.upload_intake.resolve_upload(
                    str(snapshot["source_upload_id"]), expected_scope=scope.as_dict(),
                    expected_intent="outline_import", expected_sha256=str(snapshot["source_upload_sha256"]),
                )
                plan = self.plan_builder.build(import_id, scope, upload.receipt, proposal)
            except Exception as exc:
                failure = {"valid": False, "errors": [self._safe_error(exc)]}
                self._write(root / "validation.yaml", failure)
                snapshot.update({
                    "state": OutlineImportState.VALIDATION_FAILED.value,
                    "validation_sha256": sha256_value(failure),
                    "plan_sha256": None,
                    "preview_sha256": None,
                    "last_error": failure["errors"][0],
                })
                self._save_snapshot(root, snapshot)
                result = self._snapshot_view(snapshot)
                self._save_command(root, command_id, request, result)
                return result
            validation = {"valid": True, "errors": [], "outline_import_plan_sha256": plan["outline_import_plan_sha256"]}
            preview = present_plan_preview(plan)
            preview["preview_sha256"] = sha256_value(preview)
            self._write(root / "resolved-plan.yaml", plan)
            self._write(root / "validation.yaml", validation)
            self._write(root / "preview.yaml", preview)
            snapshot.update({
                "state": OutlineImportState.READY_FOR_CONFIRMATION.value,
                "validation_sha256": sha256_value(validation),
                "plan_sha256": plan["outline_import_plan_sha256"],
                "preview_sha256": preview["preview_sha256"],
                "last_error": None,
            })
            self._save_snapshot(root, snapshot)
            result = self._snapshot_view(snapshot)
            self._save_command(root, command_id, request, result)
            return result

    def confirm_outline_import(
        self,
        import_id: str,
        *,
        command_id: str,
        scope: OutlineScope,
        expected_snapshot_token: str,
        approved_plan_sha256: str,
        documents: Sequence[Mapping[str, str]],
    ) -> dict[str, Any]:
        scope = self.resolve_scope(scope)
        root, _ = self._load(import_id, scope)
        with self._lock(root):
            snapshot = self._read(root / "snapshot.yaml")
            self._require_formal_current(root, snapshot, scope)
            request = {
                "operation": "confirm_outline_import",
                "expected_snapshot_token": expected_snapshot_token,
                "approved_plan_sha256": approved_plan_sha256,
                "documents": [dict(row) for row in documents],
            }
            prior = self._existing_command(root, command_id, request)
            if prior is not None:
                return prior
            if snapshot["state"] == OutlineImportState.IMPORTING.value and self._pending_matches(root, command_id, request):
                return self._publish_stored_plan(root, snapshot, scope, command_id, request)
            self._require_state(snapshot, {OutlineImportState.READY_FOR_CONFIRMATION, OutlineImportState.IMPORT_FAILED})
            if snapshot.get("snapshot_token") != expected_snapshot_token:
                raise OutlineMiddlewareError("OUTLINE_SNAPSHOT_STALE", "Outline import snapshot has changed.")
            if snapshot.get("plan_sha256") != approved_plan_sha256:
                raise OutlineMiddlewareError("OUTLINE_APPROVAL_STALE", "Approved Outline plan hash does not match.")
            stored_plan = self._read(root / "resolved-plan.yaml")
            self._validate_approved_documents(stored_plan, documents)
            upload = self.upload_intake.resolve_upload(
                str(snapshot["source_upload_id"]), expected_scope=scope.as_dict(),
                expected_intent="outline_import", expected_sha256=str(snapshot["source_upload_sha256"]),
            )
            proposal = self._read(root / "proposal.yaml")
            current_plan = self.plan_builder.build(import_id, scope, upload.receipt, proposal)
            if current_plan["outline_import_plan_sha256"] != approved_plan_sha256:
                raise OutlineMiddlewareError("OUTLINE_CONFIRMATION_STALE", "Outline target dependencies changed after preview.")
            self._save_pending(root, command_id, request)
            snapshot["state"] = OutlineImportState.IMPORTING.value
            snapshot["last_error"] = None
            self._save_snapshot(root, snapshot)
            return self._publish_stored_plan(root, snapshot, scope, command_id, request)

    def cancel_outline_import(
        self,
        import_id: str,
        *,
        command_id: str,
        scope: OutlineScope,
    ) -> dict[str, Any]:
        scope = self.resolve_scope(scope)
        root, _ = self._load(import_id, scope)
        request = {"operation": "cancel_outline_import"}
        with self._lock(root):
            snapshot = self._read(root / "snapshot.yaml")
            self._recover_expired(root, snapshot)
            snapshot = self._read(root / "snapshot.yaml")
            prior = self._existing_command(root, command_id, request)
            if prior is not None:
                return prior
            state = OutlineImportState(snapshot["state"])
            self._require_state(snapshot, {
                OutlineImportState.STAGED,
                OutlineImportState.ANALYZING,
                OutlineImportState.ANALYSIS_FAILED,
                OutlineImportState.PROPOSAL_READY,
                OutlineImportState.FORMAL_STALE,
                OutlineImportState.VALIDATION_FAILED,
                OutlineImportState.READY_FOR_CONFIRMATION,
            })
            call_id = snapshot.get("active_call_id")
            if state == OutlineImportState.ANALYZING and call_id:
                attempt = self._read_attempt(root, str(call_id))
                if attempt:
                    attempt.update({
                        "status": "CANCELLED",
                        "failure_code": "ANALYSIS_CANCELLED",
                        "finished_at": self._now_iso(),
                    })
                    self._save_attempt(root, attempt)
            snapshot.update({
                "state": OutlineImportState.CANCELLED.value,
                "active_call_id": None,
                "analysis_deadline_at": None,
                "last_error": None,
                "production_effect": "verified_unchanged",
            })
            self._save_snapshot(root, snapshot)
            result = self._snapshot_view(snapshot)
            if call_id:
                self._reconcile_pending_attempt(root, str(call_id), result)
            self._save_command(root, command_id, request, result)
            return result

    def get_outline_import_snapshot(self, import_id: str, scope: OutlineScope) -> dict[str, Any]:
        scope = self.resolve_scope(scope)
        root, _ = self._load(import_id, scope)
        with self._lock(root):
            snapshot = self._read(root / "snapshot.yaml")
            self._recover_expired(root, snapshot)
            self._refresh_formal_binding(root, snapshot, scope)
            return self._snapshot_view(self._read(root / "snapshot.yaml"))

    def get_outline_import_artifact(self, import_id: str, scope: OutlineScope, name: str) -> dict[str, Any]:
        scope = self.resolve_scope(scope)
        root, _ = self._load(import_id, scope)
        allowed = {"proposal", "preview", "verification"}
        if name not in allowed:
            raise OutlineMiddlewareError("OUTLINE_ARTIFACT_INVALID", "Unsupported Outline product artifact.")
        with self._lock(root):
            snapshot = self._read(root / "snapshot.yaml")
            self._recover_expired(root, snapshot)
            self._refresh_formal_binding(root, snapshot, scope)
            return self._read(root / f"{name}.yaml")

    def _publish_stored_plan(
        self,
        root: Path,
        snapshot: dict[str, Any],
        scope: OutlineScope,
        command_id: str,
        request: Mapping[str, Any],
    ) -> dict[str, Any]:
        plan = self._read(root / "resolved-plan.yaml")
        report: Mapping[str, Any] | None = None
        try:
            input_documents = [copy.deepcopy(row["input_document"]) for row in plan["documents"]]
            report = import_outline_documents(
                self.library_root,
                self.index_root,
                input_documents,
                replace=bool(plan["core_arguments"]["replace"]),
                new_version=plan["core_arguments"].get("new_version"),
                workspace_root=self.workspace_root,
            )
            snapshot["state"] = OutlineImportState.VERIFYING.value
            self._save_snapshot(root, snapshot)
            verification = {
                "schema_version": OUTLINE_IMPORT_SCHEMA_VERSION,
                "import_id": snapshot["import_id"],
                "status": "passed",
                "target_scope": scope.as_dict(),
                "outline_import_plan_sha256": plan["outline_import_plan_sha256"],
                "documents": [
                    {
                        "proposal_document_id": row["proposal_document_id"],
                        "document_id": row["resolved_document"]["metadata"]["document_id"],
                        "document_key": row["resolved_document"]["metadata"]["document_key"],
                        "source_hash": row["resolved_document"]["metadata"]["source_hash"],
                        "operation": row["operation"],
                    }
                    for row in plan["documents"]
                ],
                "core_evidence": {
                    "parsed_documents": report["outline_import"]["parsed_documents"],
                    "created": len(report["outline_import"]["create"]),
                    "replaced": len(report["outline_import"]["replace"]),
                    "unchanged": len(report["outline_import"]["unchanged"]),
                    "index_scope": scope.story_id if report["outline_import"]["index_actions"] else None,
                    "transaction_completed": True,
                },
            }
            verification["verification_sha256"] = sha256_value(verification)
            self._write(root / "verification.yaml", verification)
            snapshot.update({
                "state": OutlineImportState.VERIFIED.value,
                "verification_sha256": verification["verification_sha256"],
                "production_effect": "verified_outline_import",
                "last_error": None,
            })
            self._save_snapshot(root, snapshot)
        except Exception as exc:
            snapshot["state"] = OutlineImportState.IMPORT_FAILED.value
            snapshot["last_error"] = self._safe_error(exc)
            snapshot["production_effect"] = (
                "core_transaction_failed"
                if report is None
                else "core_publication_committed_verification_incomplete"
            )
            self._save_snapshot(root, snapshot)
        result = self._snapshot_view(snapshot)
        self._save_command(root, command_id, request, result)
        return result

    @staticmethod
    def _merge_outline_editable_update(
        root: Path,
        proposal: Mapping[str, Any],
    ) -> dict[str, Any]:
        current = OutlineApplicationService._read(root / "proposal.yaml")
        existing_rows = current.get("documents")
        incoming_rows = proposal.get("documents")
        if not isinstance(existing_rows, list) or not isinstance(incoming_rows, list):
            raise OutlineMiddlewareError("OUTLINE_PROPOSAL_INVALID", "Proposal documents are invalid.")
        by_id = {
            str(row.get("proposal_document_id")): row
            for row in existing_rows
            if isinstance(row, Mapping)
        }
        incoming_ids = [
            str(row.get("proposal_document_id", ""))
            for row in incoming_rows
            if isinstance(row, Mapping)
        ]
        if len(incoming_ids) != len(incoming_rows) or len(set(incoming_ids)) != len(incoming_ids):
            raise OutlineMiddlewareError("OUTLINE_PROPOSAL_INVALID", "Proposal document selectors are invalid.")
        if set(incoming_ids) != set(by_id):
            raise OutlineMiddlewareError("OUTLINE_PROPOSAL_ID_INVALID", "Proposal document selectors changed.")
        editable = {
            "proposal_document_id", "title", "level", "outline_id", "coordinate_intention",
            "content", "operation_intention", "version_intention", "included",
        }
        rows: list[dict[str, Any]] = []
        for raw in incoming_rows:
            row = dict(raw)
            if set(row) - editable:
                raise OutlineMiddlewareError("OUTLINE_PROPOSAL_INVALID", "Proposal contains read-only fields.")
            base = copy.deepcopy(dict(by_id[str(row["proposal_document_id"])]))
            base.update(row)
            rows.append(base)
        return {"documents": rows}

    @staticmethod
    def _normalize_proposal(
        value: Mapping[str, Any],
        *,
        import_id: str,
        source_upload_id: str,
        source_upload_sha256: str,
    ) -> dict[str, Any]:
        if not isinstance(value, Mapping) or not isinstance(value.get("documents"), list):
            raise OutlineMiddlewareError("OUTLINE_PROPOSAL_INVALID", "OutlineProposal.documents must be a list.")
        documents = []
        seen: set[str] = set()
        for index, raw in enumerate(value["documents"]):
            if not isinstance(raw, Mapping):
                raise OutlineMiddlewareError("OUTLINE_PROPOSAL_INVALID", f"documents[{index}] must be an object.")
            row = copy.deepcopy(dict(raw))
            proposal_id = str(row.get("proposal_document_id", ""))
            if not proposal_id or proposal_id in seen or any(part in proposal_id for part in ("/", "\\", "..")):
                raise OutlineMiddlewareError("OUTLINE_PROPOSAL_INVALID", "proposal_document_id must be unique and path-safe.")
            seen.add(proposal_id)
            if not isinstance(row.get("included"), bool):
                raise OutlineMiddlewareError("OUTLINE_PROPOSAL_INVALID", "included must be boolean.")
            if row.get("operation_intention") not in {"add", "replace"}:
                raise OutlineMiddlewareError("OUTLINE_PROPOSAL_INVALID", "operation_intention is invalid.")
            documents.append(row)
        return {
            "schema_version": OUTLINE_IMPORT_SCHEMA_VERSION,
            "import_id": import_id,
            "source_upload_id": source_upload_id,
            "source_upload_sha256": source_upload_sha256,
            "documents": documents,
        }

    @staticmethod
    def _formal_document_value(document: Any) -> dict[str, Any]:
        return {"metadata": copy.deepcopy(dict(document.metadata)), **copy.deepcopy(dict(document.body))}

    @classmethod
    def _formal_document_view(cls, document: Any) -> dict[str, Any]:
        value = cls._formal_document_value(document)
        metadata = value["metadata"]
        level = str(metadata.get("outline_level", ""))
        coordinate = {
            key: metadata.get(key)
            for key in ("volume", "chapter", "scene")
            if metadata.get(key) is not None
        }
        return {
            "document_id": document.document_id,
            "document_key": str(metadata.get("document_key", "")),
            "level": level,
            "outline_id": str(metadata.get("outline_id")) if metadata.get("outline_id") is not None else None,
            "title": str(metadata.get("title") or document.document_id),
            "version": str(metadata.get("version", "")),
            "status": str(metadata.get("status", "")),
            "updated_at": str(metadata.get("updated_at")) if metadata.get("updated_at") is not None else None,
            "coordinate": coordinate,
            "content": copy.deepcopy(dict(document.body.get("outline", {}))),
            "document_sha256": formal_document_sha256(document),
        }

    @classmethod
    def _formal_proposal_document(cls, document: Any) -> dict[str, Any]:
        view = cls._formal_document_view(document)
        return {
            "proposal_document_id": "formal-" + sha256_value({"document_key": view["document_key"]})[:20],
            "title": view["title"],
            "level": view["level"],
            "outline_id": view["outline_id"],
            "coordinate_intention": view["coordinate"],
            "operation_intention": "replace",
            "version_intention": "auto_increment",
            "content": {"outline": view["content"]},
            "included": True,
        }

    def _refresh_formal_binding(
        self,
        root: Path,
        snapshot: dict[str, Any],
        scope: OutlineScope,
    ) -> bool:
        if snapshot.get("source_kind") != "formal_outline":
            return True
        state = OutlineImportState(str(snapshot["state"]))
        if state in TERMINAL_STATES or state in {OutlineImportState.IMPORTING, OutlineImportState.VERIFYING}:
            return True
        current = str(self.get_formal_outline(scope)["outline_snapshot_token"])
        expected = str(snapshot.get("formal_outline_snapshot_token") or "")
        if current == expected:
            return True
        for filename in ("validation.yaml", "resolved-plan.yaml", "preview.yaml", "verification.yaml"):
            (root / filename).unlink(missing_ok=True)
        snapshot.update({
            "state": OutlineImportState.FORMAL_STALE.value,
            "validation_sha256": None,
            "plan_sha256": None,
            "preview_sha256": None,
            "verification_sha256": None,
            "last_error": {
                "code": "OUTLINE_FORMAL_STALE",
                "message": "Formal Outline changed; create a new Proposal from the current version.",
                "details": {},
            },
            "production_effect": "verified_unchanged",
        })
        self._save_snapshot(root, snapshot)
        return False

    def _require_formal_current(self, root: Path, snapshot: dict[str, Any], scope: OutlineScope) -> None:
        if not self._refresh_formal_binding(root, snapshot, scope):
            raise OutlineMiddlewareError(
                "OUTLINE_FORMAL_STALE",
                "Formal Outline changed; create a new Proposal from the current version.",
            )

    def _set_proposal(self, root: Path, snapshot: dict[str, Any], proposal: Mapping[str, Any]) -> None:
        self._write(root / "proposal.yaml", proposal)
        for filename in ("validation.yaml", "resolved-plan.yaml", "preview.yaml", "verification.yaml"):
            (root / filename).unlink(missing_ok=True)
        snapshot.update({
            "state": OutlineImportState.PROPOSAL_READY.value,
            "active_call_id": None,
            "analysis_deadline_at": None,
            "proposal_sha256": sha256_value(proposal),
            "validation_sha256": None,
            "plan_sha256": None,
            "preview_sha256": None,
            "verification_sha256": None,
            "last_error": None,
            "production_effect": "verified_unchanged",
        })
        self._save_snapshot(root, snapshot)

    @staticmethod
    def _validate_approved_documents(plan: Mapping[str, Any], documents: Sequence[Mapping[str, str]]) -> None:
        expected = {
            (str(row["proposal_document_id"]), str(row["normalized_document_sha256"]))
            for row in plan.get("documents", [])
        }
        actual = {
            (str(row.get("proposal_document_id", "")), str(row.get("normalized_document_sha256", "")))
            for row in documents
        }
        if len(actual) != len(documents) or actual != expected:
            raise OutlineMiddlewareError("OUTLINE_APPROVAL_STALE", "Approved Outline document hashes do not match the plan.")

    def _capabilities(self, state: OutlineImportState) -> list[str]:
        values = {
            OutlineImportState.STAGED: ["analyze_outline_import", "cancel_outline_import"],
            OutlineImportState.ANALYZING: ["cancel_outline_import"],
            OutlineImportState.ANALYSIS_FAILED: ["retry_analysis", "cancel_outline_import"],
            OutlineImportState.PROPOSAL_READY: ["update_outline_proposal", "validate_outline_proposal", "cancel_outline_import"],
            OutlineImportState.VALIDATION_FAILED: ["update_outline_proposal", "validate_outline_proposal", "cancel_outline_import"],
            OutlineImportState.READY_FOR_CONFIRMATION: ["update_outline_proposal", "confirm_outline_import", "cancel_outline_import"],
            OutlineImportState.IMPORT_FAILED: ["confirm_outline_import", "cancel_outline_import"],
            OutlineImportState.FORMAL_STALE: ["cancel_outline_import"],
        }
        capabilities = list(values.get(state, []))
        if self.proposal_executor is None:
            capabilities = [
                value for value in capabilities
                if value not in {"analyze_outline_import", "retry_analysis"}
            ]
        return capabilities

    def _snapshot_view(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        snapshot["capabilities"] = self._capabilities(OutlineImportState(snapshot["state"]))
        snapshot["snapshot_token"] = snapshot_token(snapshot)
        result = present_snapshot(snapshot)
        result["capabilities"] = list(snapshot["capabilities"])
        result["active_call_id"] = snapshot.get("active_call_id")
        result["analysis_deadline_at"] = snapshot.get("analysis_deadline_at")
        return result

    def _save_snapshot(self, root: Path, snapshot: dict[str, Any]) -> None:
        snapshot["updated_at"] = _now()
        snapshot["capabilities"] = self._capabilities(OutlineImportState(snapshot["state"]))
        snapshot["snapshot_token"] = snapshot_token(snapshot)
        self._write(root / "snapshot.yaml", snapshot)

    def _load(self, import_id: str, scope: OutlineScope) -> tuple[Path, dict[str, Any]]:
        root = self._root(scope, import_id)
        snapshot = self._read(root / "snapshot.yaml")
        if snapshot.get("target_scope") != scope.as_dict():
            raise OutlineMiddlewareError("OUTLINE_SCOPE_INVALID", "Outline import belongs to another scope.")
        return root, snapshot

    def _root(self, scope: OutlineScope, import_id: str) -> Path:
        if not import_id.startswith("oi-") or any(part in import_id for part in ("/", "\\", "..")):
            raise OutlineMiddlewareError("OUTLINE_IMPORT_ID_INVALID", "Invalid Outline import identity.")
        return story_runtime_root(self.library_root, scope.story_id) / "outline-imports" / import_id

    @staticmethod
    def _require_state(snapshot: Mapping[str, Any], allowed: set[OutlineImportState]) -> None:
        state = OutlineImportState(str(snapshot.get("state")))
        if state not in allowed:
            raise OutlineMiddlewareError("OUTLINE_COMMAND_NOT_ALLOWED", f"Command is not allowed from {state.value}.")

    def _now(self) -> datetime:
        value = self._clock()
        if not isinstance(value, datetime):
            raise TypeError("clock must return datetime")
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def _now_iso(self) -> str:
        return self._iso(self._now())

    @staticmethod
    def _iso(value: datetime) -> str:
        return value.astimezone(timezone.utc).isoformat()

    @staticmethod
    def _parse_iso(value: str) -> datetime:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)

    @staticmethod
    def _safe_error(exc: Exception) -> dict[str, Any]:
        if isinstance(exc, OutlineMiddlewareError):
            return exc.as_dict()
        if isinstance(exc, UploadIntakeError):
            return exc.as_dict()
        if isinstance(exc, (OutlineError, OutlineConflictError)):
            return {
                "code": "OUTLINE_VALIDATION_FAILED",
                "message": "Outline proposal failed deterministic Core validation.",
                "details": {},
            }
        return {"code": "OUTLINE_OPERATION_FAILED", "message": "Outline operation failed safely.", "details": {}}

    @staticmethod
    def _write(path: Path, value: Mapping[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("x", encoding="utf-8") as stream:
                stream.write(yaml.safe_dump(dict(value), allow_unicode=True, sort_keys=False, width=120))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    @staticmethod
    def _read(path: Path) -> dict[str, Any]:
        if not path.is_file():
            raise OutlineMiddlewareError("OUTLINE_ARTIFACT_MISSING", f"Missing Outline artifact: {path.name}")
        value = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(value, dict):
            raise OutlineMiddlewareError("OUTLINE_ARTIFACT_INVALID", f"Invalid Outline artifact: {path.name}")
        return value

    def _existing_command(self, root: Path, command_id: str, request: Mapping[str, Any]) -> dict[str, Any] | None:
        path = self._command_path(root, command_id)
        if not path.is_file():
            return None
        receipt = self._read(path)
        if receipt.get("request_sha256") != sha256_value(request):
            raise OutlineMiddlewareError("COMMAND_ID_REUSE_CONFLICT", "command_id was reused for another request.")
        result = receipt.get("result")
        if isinstance(result, Mapping):
            return dict(result)
        if receipt.get("status") == "accepted" and (root / "snapshot.yaml").is_file():
            snapshot = self._read(root / "snapshot.yaml")
            if snapshot.get("state") in {
                OutlineImportState.ANALYZING.value,
                OutlineImportState.PROPOSAL_READY.value,
                OutlineImportState.ANALYSIS_FAILED.value,
                OutlineImportState.CANCELLED.value,
                OutlineImportState.VERIFIED.value,
            }:
                return self._snapshot_view(snapshot)
        return None

    def _pending_matches(self, root: Path, command_id: str, request: Mapping[str, Any]) -> bool:
        path = self._command_path(root, command_id)
        if not path.is_file():
            return False
        receipt = self._read(path)
        return receipt.get("status") == "accepted" and receipt.get("request_sha256") == sha256_value(request)

    def _save_pending(
        self,
        root: Path,
        command_id: str,
        request: Mapping[str, Any],
        *,
        call_id: str | None = None,
        deadline_at: str | None = None,
    ) -> None:
        receipt: dict[str, Any] = {
            "command_id": command_id,
            "request_sha256": sha256_value(request),
            "status": "accepted",
            "accepted_at": _now(),
        }
        if call_id is not None:
            receipt["call_id"] = call_id
        if deadline_at is not None:
            receipt["deadline_at"] = deadline_at
        self._write(self._command_path(root, command_id), receipt)

    def _save_command(
        self,
        root: Path,
        command_id: str,
        request: Mapping[str, Any],
        result: Mapping[str, Any],
        *,
        call_id: str | None = None,
    ) -> None:
        receipt: dict[str, Any] = {
            "command_id": command_id,
            "request_sha256": sha256_value(request),
            "result": dict(result),
            "completed_at": _now(),
        }
        if call_id is not None:
            receipt.update({"status": "completed", "call_id": call_id})
        self._write(self._command_path(root, command_id), receipt)

    def _save_attempt(self, root: Path, attempt: Mapping[str, Any]) -> None:
        call_id = str(attempt.get("call_id", ""))
        if not call_id or any(part in call_id for part in ("/", "\\", "..")):
            raise OutlineMiddlewareError("OUTLINE_ATTEMPT_INVALID", "Invalid Outline analysis call identity.")
        self._write(root / "attempts" / f"{call_id}.yaml", attempt)

    def _read_attempt(self, root: Path, call_id: str) -> dict[str, Any]:
        path = root / "attempts" / f"{call_id}.yaml"
        return self._read(path) if path.is_file() else {}

    @staticmethod
    def _command_path(root: Path, command_id: str) -> Path:
        value = str(command_id).strip()
        if not value or len(value) > 128 or any(part in value for part in ("/", "\\", "..")):
            raise OutlineMiddlewareError("OUTLINE_COMMAND_INVALID", "Invalid command_id.")
        return root / "command-receipts" / f"{hashlib.sha256(value.encode('utf-8')).hexdigest()}.yaml"

    @staticmethod
    @contextmanager
    def _lock(root: Path) -> Iterator[None]:
        try:
            with advisory_lock(root / ".outline-import.lock"):
                yield
        except LockConflict as exc:
            raise OutlineMiddlewareError("OUTLINE_IMPORT_BUSY", "Outline import is busy.") from exc
