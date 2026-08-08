from __future__ import annotations

import copy
import difflib
import math
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping, Sequence

import yaml

from ..file_lock import LockConflict, advisory_lock
from ..proposal_shared.contracts import (
    ProposalExecutionContext,
    ProposalExecutionFailure,
    ProposalExecutorProtocol,
    ProposalSource,
)
from .contracts import (
    KNOWLEDGE_KIND_TO_DOCUMENT_TYPE,
    KNOWLEDGE_SCHEMA_VERSION,
    KnowledgeProposalRequest,
    KnowledgeScope,
    KnowledgeState,
    allowed_knowledge_kinds,
    sha256_bytes,
    sha256_value,
    snapshot_token,
)
from .errors import KnowledgeError
from .events import build_lifecycle_event
from .planner import resolve_import_plan, validate_proposal
from .quarantine import import_root, utc_now
from .scope import resolve_scope
from .transaction import build_exact_approval, publish, rollback_published, verify_publish
from ..upload_intake import UploadIntakeError, UploadIntakeService


class KnowledgeService:
    """Authoritative Knowledge lifecycle; transports only call these intents."""

    def __init__(
        self,
        library_root: Path,
        index_root: Path,
        *,
        capabilities: Iterable[str] = (),
        upload_intake: UploadIntakeService | None = None,
        proposal_executor: ProposalExecutorProtocol | None = None,
        logical_model_profile: str = "balanced",
        analysis_timeout_seconds: float = 240.0,
        analysis_grace_seconds: float = 5.0,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.library_root = library_root.resolve()
        self.index_root = index_root.resolve()
        self.caller_capabilities = frozenset(capabilities)
        if not isinstance(logical_model_profile, str) or not logical_model_profile.strip():
            raise ValueError("logical_model_profile must be a non-empty string")
        for name, value in (
            ("analysis_timeout_seconds", analysis_timeout_seconds),
            ("analysis_grace_seconds", analysis_grace_seconds),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or value < 0:
                raise ValueError(f"{name} must be a finite non-negative number")
        self.proposal_executor = proposal_executor
        self.logical_model_profile = logical_model_profile.strip()
        self.analysis_timeout_seconds = float(analysis_timeout_seconds)
        self.analysis_grace_seconds = float(analysis_grace_seconds)
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self.owner_instance_id = "knowledge-service-" + uuid.uuid4().hex
        from .contracts import SHARED_IMPORT_CAPABILITY
        self.upload_intake = upload_intake or UploadIntakeService(
            self.library_root,
            allow_shared=SHARED_IMPORT_CAPABILITY in self.caller_capabilities,
        )

    def create_upload(
        self,
        *,
        command_id: str,
        scope_kind: str,
        story_id: str | None,
        timeline_id: str | None,
        filename: str,
        media_type: str,
        content: bytes,
    ) -> dict[str, Any]:
        scope = resolve_scope(
            self.library_root,
            kind=scope_kind,
            story_id=story_id,
            timeline_id=timeline_id,
            capabilities=self.caller_capabilities,
        )
        request = {
            "scope": scope.as_dict(), "filename": filename, "media_type": media_type,
            "content_sha256": sha256_bytes(content),
        }
        import_id = "ki-" + sha256_value({"command_id": command_id})[:24]
        root = import_root(self.library_root, scope, import_id)
        prior = self._existing_command(root, command_id, request)
        if prior is not None:
            return prior
        try:
            intake_receipt = self.upload_intake.create_upload(
                command_id=command_id,
                target_scope=scope.as_dict(),
                upload_intent="knowledge_import",
                original_filename=filename,
                media_type=media_type,
                content=content,
            )
        except UploadIntakeError as exc:
            raise self._knowledge_upload_error(exc) from exc
        if Path(filename).suffix.lower() in {".yaml", ".yml"}:
            try:
                yaml.safe_load(content.decode("utf-8"))
            except yaml.YAMLError as exc:
                raise KnowledgeError("KNOWLEDGE_UPLOAD_CORRUPT_DOCUMENT", "YAML document cannot be parsed safely") from exc
        receipt = {
            "schema_version": KNOWLEDGE_SCHEMA_VERSION,
            "import_id": import_id,
            "upload_id": intake_receipt["upload_id"],
            "safe_filename": intake_receipt["safe_filename"],
            "media_type": intake_receipt["media_type"],
            "size": intake_receipt["size_bytes"],
            "upload_sha256": intake_receipt["upload_sha256"],
            "received_at": intake_receipt["received_at"],
            "duplicate": False,
            "intake_receipt": intake_receipt,
        }
        snapshot = {
            "schema_version": KNOWLEDGE_SCHEMA_VERSION,
            "import_id": import_id,
            "scope": scope.as_dict(),
            "state": KnowledgeState.STAGED.value,
            "upload": receipt,
            "source_upload_id": receipt["upload_id"],
            "source_upload_sha256": receipt["upload_sha256"],
            "active_call_id": None,
            "analysis_deadline_at": None,
            "last_error": None,
            "created_at": utc_now(),
            "updated_at": utc_now(),
        }
        self._save_snapshot(root, snapshot)
        result = self.get_import_snapshot(import_id, scope=scope)
        self._save_command(root, command_id, request, result)
        return result

    def analyze_import(
        self,
        import_id: str,
        *,
        command_id: str,
        scope: KnowledgeScope,
        expected_snapshot_token: str | None = None,
    ) -> dict[str, Any]:
        return self._analyze(
            import_id, command_id=command_id, scope=scope,
            operation="analyze_import", expected_snapshot_token=expected_snapshot_token,
        )

    def retry_analysis(
        self,
        import_id: str,
        *,
        command_id: str,
        scope: KnowledgeScope,
        expected_snapshot_token: str | None = None,
    ) -> dict[str, Any]:
        """Retry one failed semantic analysis with a new lifecycle attempt."""

        return self._analyze(
            import_id, command_id=command_id, scope=scope,
            operation="retry_analysis", expected_snapshot_token=expected_snapshot_token,
        )

    def _analyze(
        self,
        import_id: str,
        *,
        command_id: str,
        scope: KnowledgeScope,
        operation: str,
        expected_snapshot_token: str | None,
    ) -> dict[str, Any]:
        if self.proposal_executor is None:
            raise KnowledgeError("KNOWLEDGE_EXECUTOR_UNAVAILABLE", "No Knowledge proposal executor is configured")
        root, _ = self._load(import_id, scope)
        request_material = {
            "import_id": import_id,
            "operation": operation,
            "expected_snapshot_token": expected_snapshot_token,
        }
        with self._lock(root):
            snapshot = self._read(root / "snapshot.yaml")
            self._recover_expired(root, snapshot)
            snapshot = self._read(root / "snapshot.yaml")
            if expected_snapshot_token is not None and expected_snapshot_token != snapshot_token(snapshot):
                raise KnowledgeError("KNOWLEDGE_SNAPSHOT_STALE", "Knowledge analysis snapshot changed")
            request = {
                **request_material,
                "source_upload_sha256": snapshot.get("source_upload_sha256"),
            }
            prior = self._existing_command(root, command_id, request)
            if prior is not None:
                return prior
            state = KnowledgeState(str(snapshot.get("state")))
            if state == KnowledgeState.ANALYZING:
                return self._snapshot_result(snapshot)
            allowed_states = {
                "analyze_import": {KnowledgeState.STAGED},
                "retry_analysis": {KnowledgeState.ANALYSIS_FAILED},
            }[operation]
            self._require_state(snapshot, allowed_states)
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
            self._save_pending_command(
                root,
                command_id,
                request,
                call_id=call_id,
                deadline_at=deadline_at,
            )
            self._save_attempt(root, attempt)
            snapshot.update({
                "state": KnowledgeState.ANALYZING.value,
                "active_call_id": call_id,
                "analysis_deadline_at": deadline_at,
                "last_error": None,
            })
            self._save_snapshot(root, snapshot)

        try:
            upload = self.upload_intake.resolve_upload(
                str(snapshot.get("source_upload_id") or snapshot["upload"]["upload_id"]),
                expected_scope=scope.as_dict(),
                expected_intent="knowledge_import",
                expected_sha256=str(snapshot["source_upload_sha256"]),
            )
            source_receipt = upload.receipt
            source = ProposalSource(
                upload_id=str(source_receipt["upload_id"]),
                safe_filename=str(source_receipt["safe_filename"]),
                original_filename_display=str(source_receipt["original_filename_display"]),
                media_type=str(source_receipt["media_type"]),
                size_bytes=int(source_receipt["size_bytes"]),
                upload_sha256=str(source_receipt["upload_sha256"]),
                target_scope=dict(source_receipt["target_scope"]),
                upload_intent=str(source_receipt["upload_intent"]),
                text=upload.text(),
            )
            request = KnowledgeProposalRequest(
                context=ProposalExecutionContext(
                    import_id=import_id,
                    command_id=command_id,
                    call_id=call_id,
                    scope_kind=scope.kind,
                    story_id=scope.story_id,
                    timeline_id=scope.timeline_id,
                    intent="knowledge_import",
                    logical_model_profile=self.logical_model_profile,
                ),
                source=source,
                allowed_kinds=tuple(sorted(allowed_knowledge_kinds(scope, self.caller_capabilities))),
                capabilities=tuple(sorted(self.caller_capabilities)),
            )
            proposal = self.proposal_executor.execute(request)
            if not isinstance(proposal, Mapping):
                raise TypeError("Knowledge proposal executor returned a non-object result")
            proposal = dict(proposal)
            if proposal.get("schema_version") != KNOWLEDGE_SCHEMA_VERSION:
                raise ValueError("Knowledge proposal schema identity is invalid")
            if proposal.get("import_id") != import_id:
                raise ValueError("Knowledge proposal import identity is invalid")
            if proposal.get("source_upload_sha256") != snapshot["source_upload_sha256"]:
                raise ValueError("Knowledge proposal source identity is invalid")
        except Exception as exc:
            return self._finalize_analysis(
                root,
                import_id,
                scope,
                command_id,
                request_material | {"source_upload_sha256": snapshot.get("source_upload_sha256")},
                call_id,
                failure=self._analysis_failure(exc, call_id),
            )
        return self._finalize_analysis(
            root,
            import_id,
            scope,
            command_id,
            request_material | {"source_upload_sha256": snapshot.get("source_upload_sha256")},
            call_id,
            proposal=proposal,
        )

    def _finalize_analysis(
        self,
        root: Path,
        import_id: str,
        scope: KnowledgeScope,
        command_id: str,
        request: Mapping[str, Any],
        call_id: str,
        *,
        proposal: Mapping[str, Any] | None = None,
        failure: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._lock(root):
            snapshot = self._read(root / "snapshot.yaml")
            if snapshot.get("state") != KnowledgeState.ANALYZING.value or snapshot.get("active_call_id") != call_id:
                self._mark_attempt_stale(root, call_id)
                return self._snapshot_result(snapshot)
            attempt = self._read_attempt(root, call_id)
            if proposal is not None:
                result = self._set_proposal(root, snapshot, proposal, source="ai")
                snapshot = self._read(root / "snapshot.yaml")
                snapshot.update({"active_call_id": None, "analysis_deadline_at": None, "last_error": None})
                self._save_snapshot(root, snapshot)
                result = self._snapshot_result(snapshot)
                attempt.update({
                    "status": "SUCCEEDED",
                    "finished_at": self._now_iso(),
                    "semantic_result_sha256": sha256_value(proposal),
                })
            else:
                error = dict(failure or self._analysis_failure(None, call_id))
                snapshot.update({
                    "state": KnowledgeState.ANALYSIS_FAILED.value,
                    "active_call_id": None,
                    "analysis_deadline_at": None,
                    "last_error": error,
                })
                self._save_snapshot(root, snapshot)
                result = self._snapshot_result(snapshot)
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
        if snapshot.get("state") != KnowledgeState.ANALYZING.value:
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
            "message": "Knowledge analysis exceeded its deadline and was recovered safely.",
            "details": {},
        }
        snapshot.update({
            "state": KnowledgeState.ANALYSIS_FAILED.value,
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
        result = self._snapshot_result(snapshot)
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
            return {
                "code": exc.code,
                "message": exc.safe_message,
                "details": details,
            }
        if isinstance(exc, UploadIntakeError):
            mapped = KnowledgeService._knowledge_upload_error(exc)
            return {"code": mapped.code, "message": "Knowledge analysis failed safely.", "details": {}}
        if isinstance(exc, KnowledgeError):
            return {"code": exc.code, "message": "Knowledge analysis failed safely.", "details": {}}
        return {
            "code": "KNOWLEDGE_ANALYSIS_FAILED",
            "message": "Knowledge analysis failed safely.",
            "details": {},
        }

    def _mark_attempt_stale(self, root: Path, call_id: str) -> None:
        attempt = self._read_attempt(root, call_id)
        if not attempt:
            return
        attempt.update({
            "status": "STALE",
            "finished_at": self._now_iso(),
        })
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

    def _snapshot_result(self, snapshot: Mapping[str, Any]) -> dict[str, Any]:
        result = dict(snapshot)
        state = KnowledgeState(str(result["state"]))
        result["snapshot_token"] = snapshot_token(result)
        result["capabilities"] = self._capabilities(state, snapshot)
        result["cleanup_eligible"] = result["state"] in {
            KnowledgeState.CANCELLED.value,
            KnowledgeState.VERIFIED.value,
        }
        return result

    def update_proposal(
        self,
        import_id: str,
        proposal: Mapping[str, Any],
        *,
        command_id: str,
        scope: KnowledgeScope,
        expected_snapshot_token: str | None = None,
    ) -> dict[str, Any]:
        root, snapshot = self._load(import_id, scope)
        if expected_snapshot_token is not None:
            if expected_snapshot_token != snapshot_token(snapshot):
                raise KnowledgeError("KNOWLEDGE_SNAPSHOT_STALE", "Knowledge proposal snapshot changed before the update")
            proposal = self._merge_editable_update(root, proposal)
        request = {"operation": "update_proposal", "proposal": proposal}
        prior = self._existing_command(root, command_id, request)
        if prior is not None:
            return prior
        self._require_state(snapshot, {
            KnowledgeState.STAGED, KnowledgeState.PROPOSAL_READY, KnowledgeState.VALIDATION_FAILED,
            KnowledgeState.READY_FOR_CONFIRMATION, KnowledgeState.AWAITING_APPROVAL,
        })
        value = dict(proposal)
        value["schema_version"] = KNOWLEDGE_SCHEMA_VERSION
        value["import_id"] = import_id
        value["source_upload_sha256"] = snapshot["source_upload_sha256"]
        result = self._set_proposal(root, snapshot, value, source="user")
        self._save_command(root, command_id, request, result)
        return result

    def split_proposal_document(
        self,
        import_id: str,
        *,
        proposal_document_id: str,
        split_offset: int,
        command_id: str,
        scope: KnowledgeScope,
        expected_snapshot_token: str,
    ) -> dict[str, Any]:
        """Split one string document while keeping Proposal identity server-owned."""

        root, _ = self._load(import_id, scope)
        request = {
            "operation": "split_proposal_document",
            "proposal_document_id": proposal_document_id,
            "split_offset": split_offset,
            "expected_snapshot_token": expected_snapshot_token,
        }
        with self._lock(root):
            prior = self._existing_command(root, command_id, request)
            if prior is not None:
                return prior
            snapshot = self._read(root / "snapshot.yaml")
            if expected_snapshot_token != snapshot_token(snapshot):
                raise KnowledgeError("KNOWLEDGE_SNAPSHOT_STALE", "Knowledge proposal snapshot changed before the split")
            self._require_state(snapshot, {
                KnowledgeState.PROPOSAL_READY,
                KnowledgeState.VALIDATION_FAILED,
                KnowledgeState.READY_FOR_CONFIRMATION,
            })
            if isinstance(split_offset, bool) or not isinstance(split_offset, int):
                raise KnowledgeError("KNOWLEDGE_SPLIT_INVALID", "Split offset must be an integer")

            proposal = self._read(root / "proposal.yaml")
            rows = proposal.get("documents")
            if not isinstance(rows, list):
                raise KnowledgeError("KNOWLEDGE_DOCUMENT_INVALID", "Proposal documents are invalid")
            matches = [
                index for index, row in enumerate(rows)
                if isinstance(row, Mapping) and row.get("proposal_document_id") == proposal_document_id
            ]
            if len(matches) != 1:
                raise KnowledgeError("KNOWLEDGE_PROPOSAL_ID_INVALID", "Proposal document selector is invalid")
            index = matches[0]
            original = rows[index]
            assert isinstance(original, Mapping)
            content = original.get("normalized_content")
            if not isinstance(content, str):
                raise KnowledgeError("KNOWLEDGE_SPLIT_UNSUPPORTED", "Only text Knowledge documents can be split")
            characters = list(content)
            if split_offset <= 0 or split_offset >= len(characters):
                raise KnowledgeError("KNOWLEDGE_SPLIT_INVALID", "Split offset must leave content on both sides")
            first_content = "".join(characters[:split_offset])
            second_content = "".join(characters[split_offset:])
            if not first_content.strip() or not second_content.strip():
                raise KnowledgeError("KNOWLEDGE_SPLIT_INVALID", "Split must leave non-empty content on both sides")

            new_id = "knowledge-" + sha256_value({
                "namespace": "knowledge-proposal-split",
                "import_id": import_id,
                "source_proposal_document_id": proposal_document_id,
                "command_id": command_id,
            })[:24]
            existing_ids = {
                str(row.get("proposal_document_id"))
                for row in rows
                if isinstance(row, Mapping)
            }
            if new_id in existing_ids:
                raise KnowledgeError("KNOWLEDGE_PROPOSAL_ID_INVALID", "Generated split identity already exists")

            first = copy.deepcopy(dict(original))
            second = copy.deepcopy(dict(original))
            first["normalized_content"] = first_content
            second.update({
                "proposal_document_id": new_id,
                "title": f"{str(original.get('title') or '资料')}（续）",
                "normalized_content": second_content,
                "document_key_intention": new_id,
                "version_intention": None,
                "included": True,
            })
            value = copy.deepcopy(proposal)
            value["documents"] = [*rows[:index], first, second, *rows[index + 1:]]
            result = self._set_proposal(root, snapshot, value, source="user")
            self._save_command(root, command_id, request, result)
            return result

    def repair_structural_conflicts(
        self,
        import_id: str,
        *,
        command_id: str,
        scope: KnowledgeScope,
        expected_snapshot_token: str | None = None,
    ) -> dict[str, Any]:
        """Apply safe structural-conflict repairs to the editable Proposal.

        Only deterministic repairs are applied: filling missing module metadata
        from the authoritative defaults and marking an explicit new_version
        intention.  Publication still requires a fresh deterministic validation
        and an exact-plan approval.
        """

        root, snapshot = self._load(import_id, scope)
        if expected_snapshot_token is not None:
            if expected_snapshot_token != snapshot_token(snapshot):
                raise KnowledgeError("KNOWLEDGE_SNAPSHOT_STALE", "Knowledge proposal snapshot changed before the repair")
        request = {"operation": "repair_structural_conflicts"}
        prior = self._existing_command(root, command_id, request)
        if prior is not None:
            return prior
        self._require_state(snapshot, {
            KnowledgeState.PROPOSAL_READY,
            KnowledgeState.VALIDATION_FAILED,
            KnowledgeState.READY_FOR_CONFIRMATION,
        })
        proposal = self._read(root / "proposal.yaml")
        report = validate_proposal(proposal, scope=scope, source_upload_sha256=str(snapshot["source_upload_sha256"]))
        if report["status"] != "passed":
            raise KnowledgeError("KNOWLEDGE_VALIDATION_REQUIRED", "确定性校验未通过，无法自动修复结构冲突")
        plan = resolve_import_plan(self.library_root, proposal, scope=scope, validation_report=report)
        repairable = [
            conflict for conflict in plan.get("structural_conflicts", [])
            if conflict.get("repairable") and isinstance(conflict.get("repair"), Mapping)
        ]
        if not repairable:
            raise KnowledgeError("KNOWLEDGE_NO_REPAIRABLE_CONFLICT", "当前没有可一键补全的结构冲突")
        by_id = {
            str(row.get("proposal_document_id")): row
            for row in proposal.get("documents", [])
            if isinstance(row, Mapping)
        }
        repaired_ids: list[str] = []
        for conflict in repairable:
            row = by_id.get(str(conflict.get("proposal_document_id")))
            if row is None:
                continue
            repair = conflict["repair"]
            if repair.get("kind") == "fill_module_metadata":
                metadata = dict(row.get("metadata") or {})
                changed = False
                for key, value in (repair.get("fields") or {}).items():
                    if metadata.get(key) in (None, ""):
                        metadata[key] = value
                        changed = True
                if changed:
                    row["metadata"] = metadata
                    repaired_ids.append(str(conflict["proposal_document_id"]))
            elif repair.get("kind") == "set_version_intention":
                row["version_intention"] = repair.get("value")
                repaired_ids.append(str(conflict["proposal_document_id"]))
        if not repaired_ids:
            raise KnowledgeError("KNOWLEDGE_NO_REPAIRABLE_CONFLICT", "没有需要补全的字段")
        result = self._set_proposal(root, snapshot, proposal, source="repair")
        self._save_command(root, command_id, request, result)
        return result

    def _merge_editable_update(
        self,
        root: Path,
        proposal: Mapping[str, Any],
    ) -> dict[str, Any]:
        current = self._read(root / "proposal.yaml")
        existing_rows = current.get("documents")
        incoming_rows = proposal.get("documents")
        if not isinstance(existing_rows, list) or not isinstance(incoming_rows, list):
            raise KnowledgeError("KNOWLEDGE_DOCUMENT_INVALID", "Proposal documents are invalid")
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
            raise KnowledgeError("KNOWLEDGE_PROPOSAL_ID_INVALID", "Proposal document selectors are invalid")
        if set(incoming_ids) != set(by_id):
            raise KnowledgeError("KNOWLEDGE_PROPOSAL_ID_INVALID", "Proposal document selectors changed")
        editable = {
            "proposal_document_id", "title", "knowledge_kind", "entity", "normalized_content",
            "document_key_intention", "version_intention", "retrieval_queries", "included",
        }
        rows: list[dict[str, Any]] = []
        for raw in incoming_rows:
            row = dict(raw)
            if set(row) - editable:
                raise KnowledgeError("KNOWLEDGE_DOCUMENT_INVALID", "Proposal contains read-only fields")
            base = dict(by_id[str(row["proposal_document_id"])])
            base.update(row)
            base["proposed_document_type"] = KNOWLEDGE_KIND_TO_DOCUMENT_TYPE.get(
                str(base.get("knowledge_kind"))
            )
            rows.append(base)
        return {"documents": rows}

    def validate_proposal(
        self,
        import_id: str,
        *,
        command_id: str,
        scope: KnowledgeScope,
    ) -> dict[str, Any]:
        root, snapshot = self._load(import_id, scope)
        request = {"operation": "validate_proposal", "proposal_sha256": snapshot.get("proposal_sha256")}
        prior = self._existing_command(root, command_id, request)
        if prior is not None:
            return prior
        self._require_state(snapshot, {KnowledgeState.PROPOSAL_READY, KnowledgeState.VALIDATION_FAILED})
        proposal = self._read(root / "proposal.yaml")
        snapshot["state"] = KnowledgeState.VALIDATING.value
        self._save_snapshot(root, snapshot)
        report = validate_proposal(proposal, scope=scope, source_upload_sha256=str(snapshot["source_upload_sha256"]))
        self._write(root / "validation.yaml", report)
        snapshot["validation_sha256"] = report["validation_sha256"]
        if report["status"] != "passed":
            snapshot["state"] = KnowledgeState.VALIDATION_FAILED.value
            self._save_snapshot(root, snapshot)
            result = self.get_import_snapshot(import_id, scope=scope)
            self._save_command(root, command_id, request, result)
            return result
        plan = resolve_import_plan(self.library_root, proposal, scope=scope, validation_report=report)
        self._write(root / "resolved-plan.yaml", plan)
        snapshot["confirmation_actions"] = self._confirmation_actions(plan)
        preview = self._build_preview(plan)
        self._write(root / "preview.yaml", preview)
        snapshot.update({
            "plan_sha256": plan["import_plan_sha256"],
            "preview_sha256": preview["preview_sha256"],
            "state": KnowledgeState.READY_FOR_CONFIRMATION.value,
        })
        self._save_snapshot(root, snapshot)
        result = self.get_import_snapshot(import_id, scope=scope)
        self._save_command(root, command_id, request, result)
        return result

    def approve_knowledge_publish(
        self,
        import_id: str,
        *,
        command_id: str,
        scope: KnowledgeScope,
        expected_snapshot_token: str,
        approved_plan_sha256: str,
        documents: Sequence[Mapping[str, str]],
    ) -> dict[str, Any]:
        root, snapshot = self._load(import_id, scope)
        request = {
            "operation": "approve_knowledge_publish", "expected_snapshot_token": expected_snapshot_token,
            "approved_plan_sha256": approved_plan_sha256, "documents": list(documents),
        }
        prior = self._existing_command(root, command_id, request)
        if prior is not None:
            return prior
        plan = self._read(root / "resolved-plan.yaml")
        current_state = KnowledgeState(snapshot["state"])
        if current_state == KnowledgeState.READY_FOR_CONFIRMATION:
            if expected_snapshot_token != snapshot_token(snapshot):
                raise KnowledgeError("KNOWLEDGE_SNAPSHOT_STALE", "Import snapshot 已变化，请重新检查 Preview")
            if plan.get("structural_conflicts"):
                raise KnowledgeError(
                    "KNOWLEDGE_STRUCTURAL_CONFLICT",
                    "存在阻塞性结构冲突，请先处理预览中的冲突项",
                    details={"structural_conflicts": list(plan.get("structural_conflicts", []))},
                )
            approval = build_exact_approval(
                plan, approved_plan_sha256=approved_plan_sha256, documents=documents,
            )
            self._write(root / "approval.yaml", approval)
            self._save_pending_command(root, command_id, request)
            snapshot.update({"approval_sha256": approval["approval_sha256"], "state": KnowledgeState.AWAITING_APPROVAL.value})
            self._save_snapshot(root, snapshot)
        elif current_state in {
            KnowledgeState.AWAITING_APPROVAL, KnowledgeState.PUBLISHING,
            KnowledgeState.VERIFYING, KnowledgeState.VERIFIED,
        }:
            approval = self._read(root / "approval.yaml")
            build_exact_approval(plan, approved_plan_sha256=approved_plan_sha256, documents=documents)
            if current_state == KnowledgeState.VERIFIED:
                result = self.get_import_snapshot(import_id, scope=scope)
                self._save_command(root, command_id, request, result)
                return result
        else:
            self._require_state(snapshot, {KnowledgeState.READY_FOR_CONFIRMATION})

        transaction_root = root / "transaction"
        snapshot["state"] = KnowledgeState.PUBLISHING.value
        self._save_snapshot(root, snapshot)
        try:
            journal = publish(
                self.library_root, self.index_root, plan, approval,
                transaction_root=transaction_root,
            )
            snapshot.update({"transaction_id": journal["transaction_id"], "state": KnowledgeState.VERIFYING.value})
            self._save_snapshot(root, snapshot)
            verification = verify_publish(self.library_root, self.index_root, plan)
            self._write(root / "verification.yaml", verification)
            snapshot["verification_sha256"] = verification["verification_sha256"]
            if verification["status"] != "passed":
                rollback_published(transaction_root)
                snapshot["state"] = KnowledgeState.VERIFICATION_FAILED.value
                snapshot["production_effect"] = "rollback_verified"
            else:
                snapshot["state"] = KnowledgeState.VERIFIED.value
                snapshot["production_effect"] = "commit_verified"
        except Exception as exc:
            journal_path = transaction_root / "transaction-journal.yaml"
            if journal_path.is_file():
                journal = self._read(journal_path)
                if journal.get("status") == "COMMITTED":
                    rollback_published(transaction_root)
            snapshot["state"] = KnowledgeState.PUBLISH_FAILED.value
            snapshot["production_effect"] = self._production_effect(transaction_root)
            error = exc if isinstance(exc, KnowledgeError) else KnowledgeError("KNOWLEDGE_VERIFICATION_FAILED", str(exc))
            snapshot["last_error"] = error.as_dict()
            self._save_snapshot(root, snapshot)
            raise error from exc if error is not exc else None
        self._save_snapshot(root, snapshot)
        result = self.get_import_snapshot(import_id, scope=scope)
        self._save_command(root, command_id, request, result)
        return result

    def confirm_reference_import(
        self,
        import_id: str,
        *,
        command_id: str,
        scope: KnowledgeScope,
        expected_snapshot_token: str,
        approved_plan_sha256: str,
        documents: Sequence[Mapping[str, str]],
    ) -> dict[str, Any]:
        plan = self._read(import_root(self.library_root, scope, import_id) / "resolved-plan.yaml")
        if any(row.get("document_type") != "reference" for row in plan.get("documents", [])):
            raise KnowledgeError("KNOWLEDGE_CONFIRMATION_INVALID", "轻量 Reference 确认不能发布 Canon")
        return self.approve_knowledge_publish(
            import_id,
            command_id=command_id,
            scope=scope,
            expected_snapshot_token=expected_snapshot_token,
            approved_plan_sha256=approved_plan_sha256,
            documents=documents,
        )

    def cancel_import(self, import_id: str, *, command_id: str, scope: KnowledgeScope) -> dict[str, Any]:
        root, _ = self._load(import_id, scope)
        with self._lock(root):
            snapshot = self._read(root / "snapshot.yaml")
            self._recover_expired(root, snapshot)
            snapshot = self._read(root / "snapshot.yaml")
            request = {"operation": "cancel_import"}
            prior = self._existing_command(root, command_id, request)
            if prior is not None:
                return prior
            state = KnowledgeState(str(snapshot["state"]))
            self._require_state(snapshot, {
                KnowledgeState.STAGED, KnowledgeState.ANALYZING, KnowledgeState.ANALYSIS_FAILED,
                KnowledgeState.PROPOSAL_READY, KnowledgeState.VALIDATION_FAILED,
                KnowledgeState.READY_FOR_CONFIRMATION,
            })
            call_id = snapshot.get("active_call_id")
            if state == KnowledgeState.ANALYZING and call_id:
                attempt = self._read_attempt(root, str(call_id))
                if attempt:
                    attempt.update({
                        "status": "CANCELLED",
                        "failure_code": "ANALYSIS_CANCELLED",
                        "finished_at": self._now_iso(),
                    })
                    self._save_attempt(root, attempt)
            snapshot.update({
                "state": KnowledgeState.CANCELLED.value,
                "active_call_id": None,
                "analysis_deadline_at": None,
                "last_error": None,
                "production_effect": "verified_unchanged",
            })
            self._save_snapshot(root, snapshot)
            result = self._snapshot_result(snapshot)
            if call_id:
                self._reconcile_pending_attempt(root, str(call_id), result)
            self._save_command(root, command_id, request, result)
            return result

    def get_import_snapshot(self, import_id: str, *, scope: KnowledgeScope) -> dict[str, Any]:
        root, _ = self._load(import_id, scope)
        with self._lock(root):
            snapshot = self._read(root / "snapshot.yaml")
            self._recover_expired(root, snapshot)
            return self._snapshot_result(self._read(root / "snapshot.yaml"))

    def get_artifact(self, import_id: str, name: str, *, scope: KnowledgeScope) -> dict[str, Any]:
        if name not in {"proposal", "validation", "resolved-plan", "preview", "approval", "verification", "transaction/transaction-journal"}:
            raise KnowledgeError("KNOWLEDGE_ARTIFACT_INVALID", "未知或不可公开的 Knowledge artifact")
        root, _ = self._load(import_id, scope)
        return self._read(root / f"{name}.yaml")

    def _set_proposal(self, root: Path, snapshot: dict[str, Any], proposal: Mapping[str, Any], *, source: str) -> dict[str, Any]:
        value = dict(proposal)
        proposal_sha = sha256_value(value)
        self._write(root / "proposal.yaml", value)
        for name in ("validation.yaml", "resolved-plan.yaml", "preview.yaml", "approval.yaml", "verification.yaml"):
            (root / name).unlink(missing_ok=True)
        snapshot.pop("confirmation_actions", None)
        snapshot.update({
            "proposal_sha256": proposal_sha,
            "proposal_source": source,
            "state": KnowledgeState.PROPOSAL_READY.value,
            "active_call_id": None,
            "analysis_deadline_at": None,
            "last_error": None,
            "validation_sha256": None,
            "plan_sha256": None,
            "preview_sha256": None,
            "approval_sha256": None,
            "verification_sha256": None,
            "transaction_id": None,
            "production_effect": "verified_unchanged",
        })
        self._save_snapshot(root, snapshot)
        return self._snapshot_result(snapshot)

    def _build_preview(self, plan: Mapping[str, Any]) -> dict[str, Any]:
        rows: list[dict[str, Any]] = []
        for action in plan.get("documents", []):
            old = ""
            destination = _path_from_library(self.library_root, str(action["resolved_destination"]))
            if destination.is_file():
                old = destination.read_text(encoding="utf-8")
            new = yaml.safe_dump(action["normalized_document"], allow_unicode=True, sort_keys=False)
            diff = list(difflib.unified_diff(old.splitlines(), new.splitlines(), fromfile="current", tofile="proposed", lineterm=""))
            rows.append({key: action.get(key) for key in (
                "proposal_document_id", "normalized_document_sha256", "title", "document_type",
                "resolved_destination", "resolved_document_key", "current_version", "proposed_version",
                "resolved_supersedes", "duplicate_status", "semantic_conflict_advisories",
                "retrieval_queries",
            )} | {"validation_status": "passed", "structural_conflicts": [], "diff": diff, "index_effect": "target_scope_only"})
        preview = {
            "schema_version": KNOWLEDGE_SCHEMA_VERSION,
            "import_id": plan.get("import_id"),
            "target_scope": plan.get("target_scope"),
            "source_upload_sha256": plan.get("source_upload_sha256"),
            "import_plan_sha256": plan.get("import_plan_sha256"),
            "documents": rows,
            "structural_conflicts": plan.get("structural_conflicts", []),
            "approval_required": True,
        }
        preview["preview_sha256"] = sha256_value(preview)
        return preview

    @staticmethod
    def _confirmation_actions(plan: Mapping[str, Any]) -> list[str]:
        rows = plan.get("documents", [])
        if not isinstance(rows, list) or not rows:
            return []
        all_reference = all(
            isinstance(row, Mapping) and row.get("document_type") == "reference" for row in rows
        )
        actions = ["approve_knowledge_publish"]
        if all_reference:
            actions.insert(0, "confirm_reference_import")
        return actions

    def _capabilities(self, state: KnowledgeState, snapshot: Mapping[str, Any] | None = None) -> list[str]:
        values = {
            KnowledgeState.STAGED: ["analyze_import", "update_proposal", "cancel_import"],
            KnowledgeState.ANALYZING: ["cancel_import"],
            KnowledgeState.ANALYSIS_FAILED: ["retry_analysis", "cancel_import"],
            KnowledgeState.PROPOSAL_READY: ["update_proposal", "split_proposal_document", "validate_proposal", "cancel_import"],
            KnowledgeState.VALIDATION_FAILED: ["update_proposal", "split_proposal_document", "validate_proposal", "cancel_import"],
        }
        capabilities = list(values.get(state, []))
        if state == KnowledgeState.READY_FOR_CONFIRMATION:
            confirmation = [str(action) for action in (snapshot or {}).get("confirmation_actions") or [] if isinstance(action, str)]
            capabilities = ["update_proposal", "split_proposal_document", *confirmation, "cancel_import"]
        if self.proposal_executor is None:
            capabilities = [value for value in capabilities if value not in {"analyze_import", "retry_analysis"}]
        return capabilities

    @staticmethod
    def _require_state(snapshot: Mapping[str, Any], allowed: set[KnowledgeState]) -> None:
        state = KnowledgeState(str(snapshot.get("state")))
        if state not in allowed:
            raise KnowledgeError("KNOWLEDGE_COMMAND_NOT_ALLOWED", f"{state.value} 状态不允许该命令")

    def _load(self, import_id: str, scope: KnowledgeScope) -> tuple[Path, dict[str, Any]]:
        root = import_root(self.library_root, scope, import_id)
        snapshot = self._read(root / "snapshot.yaml")
        if snapshot.get("scope") != scope.as_dict():
            raise KnowledgeError("KNOWLEDGE_SCOPE_INVALID", "Import 不属于请求的 scope")
        return root, snapshot

    def _save_snapshot(self, root: Path, snapshot: dict[str, Any]) -> None:
        previous_state = None
        snapshot_path = root / "snapshot.yaml"
        if snapshot_path.is_file():
            previous_state = self._read(snapshot_path).get("state")
        snapshot["updated_at"] = utc_now()
        self._write(snapshot_path, snapshot)
        if previous_state != snapshot.get("state"):
            event = build_lifecycle_event(snapshot, str(previous_state) if previous_state else None)
            self._write(root / "events" / f"{event['event_id']}.yaml", event)

    @staticmethod
    def _write(path: Path, value: Mapping[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(yaml.safe_dump(dict(value), allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")
        temporary.replace(path)

    @staticmethod
    def _read(path: Path) -> dict[str, Any]:
        if not path.is_file():
            raise KnowledgeError("KNOWLEDGE_ARTIFACT_MISSING", f"缺少 Knowledge artifact: {path.name}")
        value = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(value, dict):
            raise KnowledgeError("KNOWLEDGE_ARTIFACT_INVALID", f"Knowledge artifact 必须是映射: {path.name}")
        return value

    def _existing_command(self, root: Path, command_id: str, request: Mapping[str, Any]) -> dict[str, Any] | None:
        if not command_id or any(part in command_id for part in ("/", "\\", "..")):
            raise KnowledgeError("KNOWLEDGE_COMMAND_INVALID", "command_id 包含非法路径片段")
        path = root / "command-receipts" / f"{command_id}.yaml"
        if not path.is_file():
            return None
        receipt = self._read(path)
        request_sha = sha256_value(request)
        if receipt.get("request_sha256") != request_sha:
            raise KnowledgeError("COMMAND_ID_REUSE_CONFLICT", "相同 command_id 被用于不同请求")
        result = receipt.get("result")
        if isinstance(result, Mapping):
            return dict(result)
        if receipt.get("status") == "accepted":
            snapshot = self._read(root / "snapshot.yaml")
            if snapshot.get("state") == KnowledgeState.ANALYZING.value and (
                not receipt.get("call_id") or receipt.get("call_id") == snapshot.get("active_call_id")
            ):
                return self._snapshot_result(snapshot)
        return None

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
            "completed_at": self._now_iso(),
        }
        if call_id is not None:
            receipt.update({"status": "completed", "call_id": call_id})
        self._write(root / "command-receipts" / f"{command_id}.yaml", receipt)

    def _save_pending_command(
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
            "accepted_at": self._now_iso(),
        }
        if call_id is not None:
            receipt["call_id"] = call_id
        if deadline_at is not None:
            receipt["deadline_at"] = deadline_at
        self._write(root / "command-receipts" / f"{command_id}.yaml", receipt)

    def _save_attempt(self, root: Path, attempt: Mapping[str, Any]) -> None:
        call_id = str(attempt.get("call_id", ""))
        if not call_id or any(part in call_id for part in ("/", "\\", "..")):
            raise KnowledgeError("KNOWLEDGE_ATTEMPT_INVALID", "Invalid Knowledge analysis call identity")
        self._write(root / "attempts" / f"{call_id}.yaml", attempt)

    def _read_attempt(self, root: Path, call_id: str) -> dict[str, Any]:
        path = root / "attempts" / f"{call_id}.yaml"
        return self._read(path) if path.is_file() else {}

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

    @contextmanager
    def _lock(self, root: Path) -> Iterator[None]:
        try:
            with advisory_lock(root / ".knowledge-import.lock"):
                yield
        except LockConflict as exc:
            raise KnowledgeError("KNOWLEDGE_IMPORT_BUSY", "Knowledge import is busy") from exc

    @staticmethod
    def _production_effect(transaction_root: Path) -> str:
        path = transaction_root / "transaction-journal.yaml"
        if not path.is_file():
            return "verified_unchanged"
        value = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return "rollback_verified" if value.get("status") == "ROLLED_BACK" else "unknown"

    @staticmethod
    def _knowledge_upload_error(error: UploadIntakeError) -> KnowledgeError:
        mapping = {
            "UPLOAD_FILENAME_INVALID": "KNOWLEDGE_UPLOAD_UNSAFE_FILENAME",
            "UPLOAD_TYPE_UNSUPPORTED": "KNOWLEDGE_UPLOAD_UNSUPPORTED_FORMAT",
            "UPLOAD_TOO_LARGE": "KNOWLEDGE_UPLOAD_TOO_LARGE",
            "UPLOAD_ENCODING_INVALID": "KNOWLEDGE_UPLOAD_INVALID_ENCODING",
            "UPLOAD_SCOPE_INVALID": "KNOWLEDGE_SCOPE_INVALID",
            "COMMAND_ID_REUSE_CONFLICT": "COMMAND_ID_REUSE_CONFLICT",
        }
        code = mapping.get(error.code, "KNOWLEDGE_UPLOAD_FAILED")
        return KnowledgeError(code, str(error))


def _path_from_library(library_root: Path, relative: str) -> Path:
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts:
        raise KnowledgeError("KNOWLEDGE_TARGET_INVALID", "Preview target 不是安全相对路径")
    return library_root / path
