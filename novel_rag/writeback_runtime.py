from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from .runtime import (
    ArtifactPayload,
    RuntimeErrorCode,
    RuntimeOrchestratorError,
    RuntimeState,
    RuntimeStore,
    RuntimeTaskLock,
    _artifact_map,
    resolve_active_draft_record,
    _safe_child,
    _task,
    transition_task,
)
from .writeback import (
    SimulatedWritebackCrash,
    WritebackPipelineError,
    build_approved_draft_approval,
    build_writeback_preview,
    commit_staged_transaction,
    empty_state_delta_proposal,
    prepare_approved_draft_writeback,
    production_manifest,
    rollback_transaction,
    stage_transaction,
    transaction_effectively_complete,
    validate_approved_draft_approval,
    validate_state_delta_proposal,
    validate_approved_draft_writeback_plan,
    verify_committed_writeback,
    _operation_target_path,
    sha256_bytes,
)


WRITEBACK_STATES = {
    RuntimeState.USER_APPROVED,
    RuntimeState.WRITEBACK_PREPARING,
    RuntimeState.WRITEBACK_PREPARED,
    RuntimeState.WRITEBACK_VALIDATING,
    RuntimeState.WRITEBACK_VALIDATED,
    RuntimeState.WRITEBACK_COMMITTING,
    RuntimeState.WRITEBACK_ROLLING_BACK,
    RuntimeState.WRITEBACK_ROLLED_BACK,
    RuntimeState.WRITEBACK_COMMITTED,
}


class CanonicalWritebackManager:
    def __init__(self, library_root: Path, index_root: Path, *, stale_lock_seconds: int = 3600) -> None:
        self.library_root = library_root.resolve()
        self.index_root = index_root.resolve()
        self.store = RuntimeStore(self.library_root)
        self.stale_lock_seconds = stale_lock_seconds

    def _root(self, task: Mapping[str, Any]) -> Path:
        return self.store.task_root(str(task["identity"]["story_id"]), str(task["task_id"]))

    def _read_artifact(self, task: Mapping[str, Any], record: Mapping[str, Any]) -> Any:
        self.store.verify_artifact({"runtime_task": task}, record)
        root = self._root(task)
        path = _safe_child(root / str(record["path"]), root)
        data = path.read_bytes()
        if path.suffix in {".yaml", ".yml"}:
            return yaml.safe_load(data.decode("utf-8"))
        if path.suffix == ".json":
            return json.loads(data.decode("utf-8"))
        return data.decode("utf-8")

    @staticmethod
    def _record(artifacts: Mapping[str, Mapping[str, Any]], name: str) -> Mapping[str, Any]:
        record = artifacts.get(name)
        if not isinstance(record, Mapping):
            raise WritebackPipelineError("WRITEBACK_PLAN_INVALID", f"required Runtime artifact is missing: {name}")
        return record

    def _dependencies(self, task: Mapping[str, Any]) -> dict[str, Any]:
        artifacts = _artifact_map(task)
        approved_draft = resolve_active_draft_record({"runtime_task": task})
        approval_request = self._record(artifacts, "approval_request")
        approval_request_value = self._read_artifact(task, approval_request)
        evidence_ref = approval_request_value.get("release_evidence", {}) if isinstance(approval_request_value, Mapping) else {}
        evidence_id = str(evidence_ref.get("artifact_id") or "")
        release_evidence = next(
            (row for row in task.get("artifacts", []) if isinstance(row, Mapping) and str(row.get("artifact_id")) == evidence_id),
            None,
        )
        if not isinstance(release_evidence, Mapping):
            raise WritebackPipelineError("WRITEBACK_PLAN_INVALID", "approval release evidence is missing")
        supporting_diff = artifacts.get("author-edit-diff") or artifacts.get("revision_diff")
        records = {
            "approved_draft": approved_draft,
            "approval_request": approval_request,
            "release_evidence": release_evidence,
        }
        if isinstance(supporting_diff, Mapping):
            records["supporting_diff"] = supporting_diff
        authorization = artifacts.get("revision_authorization")
        if isinstance(authorization, Mapping):
            records["revision_authorization"] = authorization
        values = {name: self._read_artifact(task, record) for name, record in records.items()}
        values["approval_request"] = approval_request_value
        return {"records": records, "values": values}

    def _append_artifact(
        self,
        task: dict[str, Any],
        *,
        stage: str,
        artifact_type: str,
        value: Any,
        validation: Mapping[str, Any],
        source_artifacts: Sequence[str] = (),
        suffix: str = ".yaml",
    ) -> dict[str, Any]:
        attempt = int(task["attempts"].get(stage, 0))
        if attempt == 0:
            attempt = 1
            task["attempts"][stage] = attempt
        payload = ArtifactPayload(value, suffix)
        record = self.store.write_artifact(
            {"runtime_task": task},
            stage=stage,
            attempt=attempt,
            artifact_type=artifact_type,
            content=payload.bytes(),
            suffix=suffix,
            validator=f"validate_{artifact_type.replace('-', '_')}",
            validator_result=validation,
            source_artifacts=source_artifacts,
        )
        task["artifacts"].append(record)
        return record

    def _checkpoint_and_transition(
        self,
        task: dict[str, Any],
        target: RuntimeState,
        *,
        stage: str,
        validation: Mapping[str, Any],
    ) -> dict[str, Any]:
        checkpoint = self.store.checkpoint(
            {"runtime_task": task}, target,
            [str(row["artifact_id"]) for row in task["artifacts"] if row.get("status") == "validated"],
        )
        task["checkpoints"].append(checkpoint)
        value = transition_task({"runtime_task": task}, target, stage=stage, validator_result=validation)
        return self.store.commit(value)

    def _runtime_error(self, exc: WritebackPipelineError, task: Mapping[str, Any], stage: str) -> RuntimeOrchestratorError:
        return RuntimeOrchestratorError(
            exc.code, str(exc), task_id=str(task["task_id"]), stage=stage,
            retryable=False, details=exc.details,
        )

    def _post_approval_integrity_error(
        self,
        exc: RuntimeOrchestratorError,
        task: Mapping[str, Any],
        stage: str,
    ) -> RuntimeOrchestratorError:
        if exc.code in {
            RuntimeErrorCode.ARTIFACT_HASH_MISMATCH.value,
            RuntimeErrorCode.ARTIFACT_MISSING.value,
            RuntimeErrorCode.CHECKPOINT_INVALID.value,
        }:
            return RuntimeOrchestratorError(
                "APPROVAL_STALE",
                "an approval-bound Runtime artifact changed after user approval",
                task_id=str(task["task_id"]),
                stage=stage,
                details={"cause": exc.as_dict()},
            )
        return exc

    def _fail(self, task: dict[str, Any], error: RuntimeOrchestratorError, *, stage: str) -> None:
        try:
            value = transition_task({"runtime_task": task}, RuntimeState.FAILED, stage=stage)
            task = _task(value)
        except RuntimeOrchestratorError:
            task["lifecycle"]["status"] = RuntimeState.FAILED.value
            task["lifecycle"]["current_stage"] = stage
        task["last_error"] = error.as_dict()
        task["stop"] = {"reason": "stage_failed", "stage": stage, "code": error.code}
        task["safety"] = {"production_write_allowed": False, "runtime_index_allowed": False}
        self.store.commit({"runtime_task": task})

    def approve(self, task_id: str, *, draft_sha256: str, story_id: str | None = None) -> dict[str, Any]:
        value = self.store.load(task_id, story_id=story_id, recover=False)
        task = _task(value)
        state = RuntimeState(task["lifecycle"]["status"])
        if state == RuntimeState.WRITEBACK_COMMITTED:
            return self._already_committed(task)
        if state == RuntimeState.USER_APPROVED:
            approval = self._read_artifact(task, self._record(_artifact_map(task), "approval"))
            if approval.get("approved_draft_sha256") == draft_sha256:
                return {"runtime_result": {"task_id": task_id, "status": state.value, "already_approved": True, "approval_id": approval.get("approval_id"), "model_calls": 0, "production_mutations": 0}}
        if state != RuntimeState.AWAITING_USER_APPROVAL:
            raise RuntimeOrchestratorError("APPROVAL_REQUIRED", "approval is accepted only at AWAITING_USER_APPROVAL", task_id=task_id, stage="user_approval")
        root = self._root(task)
        with RuntimeTaskLock(root, stale_after_seconds=self.stale_lock_seconds):
            task = _task(self.store.load(task_id, story_id=str(task["identity"]["story_id"]), recover=True))
            if RuntimeState(task["lifecycle"]["status"]) != RuntimeState.AWAITING_USER_APPROVAL:
                raise RuntimeOrchestratorError("APPROVAL_REQUIRED", "approval state changed while acquiring the task lock", task_id=task_id, stage="user_approval")
            try:
                dependencies = self._dependencies(task)
                records = dependencies["records"]
                values = dependencies["values"]
                draft_record = records["approved_draft"]
                approval_request = values["approval_request"]
                target = approval_request.get("approval_target_artifact", {}) if isinstance(approval_request, Mapping) else {}
                evidence = approval_request.get("release_evidence", {}) if isinstance(approval_request, Mapping) else {}
                if draft_sha256 != draft_record["sha256"]:
                    raise WritebackPipelineError(
                        "APPROVAL_DRAFT_HASH_MISMATCH", "requested approval hash does not match AWAITING_USER_APPROVAL",
                        details={"requested": draft_sha256, "bound": draft_record["sha256"]},
                    )
                if (
                    not isinstance(target, Mapping)
                    or target.get("artifact_id") != draft_record.get("artifact_id")
                    or target.get("sha256") != draft_record.get("sha256")
                    or not isinstance(evidence, Mapping)
                    or evidence.get("artifact_id") != records["release_evidence"].get("artifact_id")
                    or evidence.get("sha256") != records["release_evidence"].get("sha256")
                    or evidence.get("release_allowed") is not True
                ):
                    raise WritebackPipelineError("APPROVAL_STALE", "approval request no longer binds the active audited draft")
                authorization = values.get("revision_authorization") if isinstance(values.get("revision_authorization"), Mapping) else {}
                approval = build_approved_draft_approval(
                    task_id=task_id, identity=task["identity"], approved_draft=target,
                    approved_content=str(values["approved_draft"]),
                    approval_request_sha256=str(records["approval_request"]["sha256"]),
                    release_evidence_sha256=str(records["release_evidence"]["sha256"]),
                    approved_action_ids=list(authorization.get("authorized_action_ids", [])),
                )
                approval["release_evidence"] = copy.deepcopy(dict(evidence))
                validation = validate_approved_draft_approval(
                    approval, task_id=task_id, identity=task["identity"],
                    approved_draft=target, approved_content=str(values["approved_draft"]),
                    approval_request_sha256=str(records["approval_request"]["sha256"]),
                    release_evidence_sha256=str(records["release_evidence"]["sha256"]),
                )
                record = self._append_artifact(
                    task, stage="user_approval", artifact_type="approval", value=approval,
                    validation=validation,
                    source_artifacts=[str(records[name]["artifact_id"]) for name in ("approved_draft", "approval_request", "release_evidence")],
                )
                value = self._checkpoint_and_transition(task, RuntimeState.USER_APPROVED, stage="user_approval", validation=validation)
                task = _task(value)
                task["stop"] = {"reason": None, "stage": None, "code": None}
                task["lifecycle"]["completed_at"] = None
                self.store.commit({"runtime_task": task})
                return {"runtime_result": {"task_id": task_id, "status": RuntimeState.USER_APPROVED.value, "approval_id": approval["approval_id"], "approved_draft_sha256": draft_sha256, "canonical_content_sha256": approval["canonical_content_sha256"], "approval_artifact_id": record["artifact_id"], "model_calls": 0, "production_mutations": 0}}
            except WritebackPipelineError as exc:
                raise self._runtime_error(exc, task, "user_approval") from exc

    def prepare(
        self,
        task_id: str,
        *,
        story_id: str | None = None,
        state_delta_proposal: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        value = self.store.load(task_id, story_id=story_id, recover=False)
        task = _task(value)
        state = RuntimeState(task["lifecycle"]["status"])
        if state in {RuntimeState.WRITEBACK_PREPARED, RuntimeState.WRITEBACK_VALIDATING, RuntimeState.WRITEBACK_VALIDATED, RuntimeState.WRITEBACK_COMMITTING, RuntimeState.WRITEBACK_COMMITTED}:
            return {"runtime_result": {"task_id": task_id, "status": state.value, "already_prepared": True, "model_calls": 0, "production_mutations": 0}}
        if state != RuntimeState.USER_APPROVED:
            raise RuntimeOrchestratorError("APPROVAL_REQUIRED", "writeback preparation requires USER_APPROVED", task_id=task_id, stage="writeback_preparation")
        root = self._root(task)
        with RuntimeTaskLock(root, stale_after_seconds=self.stale_lock_seconds):
            task = _task(self.store.load(task_id, story_id=str(task["identity"]["story_id"]), recover=True))
            if RuntimeState(task["lifecycle"]["status"]) != RuntimeState.USER_APPROVED:
                raise RuntimeOrchestratorError("WRITEBACK_PLAN_INVALID", "writeback state changed while acquiring the task lock", task_id=task_id, stage="writeback_preparation")
            value = transition_task({"runtime_task": task}, RuntimeState.WRITEBACK_PREPARING, stage="writeback_preparation")
            value = self.store.commit(value)
            task = _task(value)
            try:
                dependencies = self._dependencies(task)
                artifacts = _artifact_map(task)
                approval_record = self._record(artifacts, "approval")
                approval = self._read_artifact(task, approval_record)
                records = dependencies["records"]
                values = dependencies["values"]
                validate_approved_draft_approval(
                    approval, task_id=task_id, identity=task["identity"],
                    approved_draft=task["active_draft"], approved_content=str(values["approved_draft"]),
                    approval_request_sha256=str(records["approval_request"]["sha256"]),
                    release_evidence_sha256=str(records["release_evidence"]["sha256"]),
                )
                proposal = copy.deepcopy(dict(state_delta_proposal)) if isinstance(state_delta_proposal, Mapping) else empty_state_delta_proposal(
                    task_id=task_id, identity=task["identity"], approved_draft_sha256=str(records["approved_draft"]["sha256"])
                )
                delta_validation = validate_state_delta_proposal(
                    proposal,
                    approved_draft=str(values["approved_draft"]), approved_draft_sha256=str(records["approved_draft"]["sha256"]),
                    library_root=self.library_root, story_id=str(task["identity"]["story_id"]), timeline_id=str(task["identity"]["timeline_id"]),
                )
                if delta_validation["status"] != "passed":
                    raise WritebackPipelineError(str(delta_validation.get("code") or "WRITEBACK_STATE_DELTA_INVALID"), "state delta proposal failed validation", details=delta_validation)
                before = production_manifest(self.library_root, self.index_root, str(task["identity"]["story_id"]))
                plan = prepare_approved_draft_writeback(
                    approval=approval,
                    approved_content=str(values["approved_draft"]),
                    supporting_diff=values.get("supporting_diff", {}),
                    release_evidence=values["approval_request"].get("release_evidence", {}),
                    current_production_manifest=before,
                    identity=task["identity"],
                    state_delta_proposal=proposal,
                    state_delta_validation=delta_validation,
                    library_root=self.library_root,
                    index_root=self.index_root,
                    task_id=task_id,
                )
                source_ids = [str(approval_record["artifact_id"]), *[str(records[name]["artifact_id"]) for name in ("approved_draft", "approval_request", "release_evidence")]]
                if "supporting_diff" in records:
                    source_ids.append(str(records["supporting_diff"]["artifact_id"]))
                self._append_artifact(task, stage="writeback_preparation", artifact_type="state_delta_proposal", value=proposal, validation={"status": "passed"}, source_artifacts=source_ids)
                self._append_artifact(task, stage="writeback_preparation", artifact_type="state_delta_validation", value=delta_validation, validation=delta_validation, source_artifacts=source_ids)
                plan_record = self._append_artifact(task, stage="writeback_preparation", artifact_type="writeback_plan", value=plan, validation={"status": "passed"}, source_artifacts=source_ids)
                value = self._checkpoint_and_transition(task, RuntimeState.WRITEBACK_PREPARED, stage="writeback_preparation", validation={"status": "passed"})
                return {"runtime_result": {"task_id": task_id, "status": RuntimeState.WRITEBACK_PREPARED.value, "transaction_id": plan["transaction_id"], "writeback_plan_artifact_id": plan_record["artifact_id"], "state_delta": delta_validation["counts"], "model_calls": int((proposal.get("extraction") or {}).get("model_calls", 0)), "production_mutations": 0}}
            except WritebackPipelineError as exc:
                error = self._runtime_error(exc, task, "writeback_preparation")
                self._fail(task, error, stage="writeback_preparation")
                raise error from exc
            except RuntimeOrchestratorError as exc:
                error = self._post_approval_integrity_error(exc, task, "writeback_preparation")
                self._fail(task, error, stage="writeback_preparation")
                raise error from exc

    def dry_run(
        self,
        task_id: str,
        *,
        story_id: str | None = None,
        state_delta_proposal: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        value = self.store.load(task_id, story_id=story_id, recover=False)
        task = _task(value)
        state = RuntimeState(task["lifecycle"]["status"])
        if state == RuntimeState.WRITEBACK_COMMITTED:
            return self._already_committed(task)
        if state == RuntimeState.USER_APPROVED:
            self.prepare(task_id, story_id=str(task["identity"]["story_id"]), state_delta_proposal=state_delta_proposal)
            task = _task(self.store.load(task_id, story_id=str(task["identity"]["story_id"]), recover=False))
            state = RuntimeState(task["lifecycle"]["status"])
        if state == RuntimeState.WRITEBACK_VALIDATED:
            artifacts = _artifact_map(task)
            preview = self._read_artifact(task, self._record(artifacts, "writeback_preview"))
            validation = self._read_artifact(task, self._record(artifacts, "writeback_validation"))
            return {"runtime_result": {"task_id": task_id, "status": state.value, "already_validated": True, "preview": preview, "validation": validation, "model_calls": 0, "production_mutations": 0}}
        if state != RuntimeState.WRITEBACK_PREPARED:
            raise RuntimeOrchestratorError("WRITEBACK_PLAN_INVALID", "writeback dry-run requires WRITEBACK_PREPARED", task_id=task_id, stage="writeback_validation")
        root = self._root(task)
        with RuntimeTaskLock(root, stale_after_seconds=self.stale_lock_seconds):
            task = _task(self.store.load(task_id, story_id=str(task["identity"]["story_id"]), recover=True))
            value = transition_task({"runtime_task": task}, RuntimeState.WRITEBACK_VALIDATING, stage="writeback_validation")
            value = self.store.commit(value)
            task = _task(value)
            try:
                artifacts = _artifact_map(task)
                dependencies = self._dependencies(task)
                records = dependencies["records"]
                values = dependencies["values"]
                approval = self._read_artifact(task, self._record(artifacts, "approval"))
                proposal_validation = self._read_artifact(task, self._record(artifacts, "state_delta_validation"))
                plan_record = self._record(artifacts, "writeback_plan")
                plan = self._read_artifact(task, plan_record)
                current = production_manifest(self.library_root, self.index_root, str(task["identity"]["story_id"]))
                validation = validate_approved_draft_writeback_plan(
                    plan,
                    approval=approval,
                    approved_draft=task["active_draft"], approved_content=str(values["approved_draft"]),
                    approval_request_sha256=str(records["approval_request"]["sha256"]), release_evidence_sha256=str(records["release_evidence"]["sha256"]),
                    release_allowed=True,
                    state_delta_validation=proposal_validation,
                    current_production_manifest=current,
                    library_root=self.library_root,
                    index_root=self.index_root,
                    committed_transaction_ids=self._committed_transaction_ids(task),
                )
                preview = build_writeback_preview(plan)
                preview_record = self._append_artifact(task, stage="writeback_validation", artifact_type="writeback_preview", value=preview, validation={"status": "passed"}, source_artifacts=[str(plan_record["artifact_id"])])
                validation_record = self._append_artifact(task, stage="writeback_validation", artifact_type="writeback_validation", value=validation, validation=validation, source_artifacts=[str(plan_record["artifact_id"])])
                if validation["status"] != "passed":
                    raise WritebackPipelineError(str(validation.get("code") or "WRITEBACK_PLAN_INVALID"), "writeback plan validation failed", details=validation)
                value = self._checkpoint_and_transition(task, RuntimeState.WRITEBACK_VALIDATED, stage="writeback_validation", validation=validation)
                return {"runtime_result": {"task_id": task_id, "status": RuntimeState.WRITEBACK_VALIDATED.value, "transaction_id": plan["transaction_id"], "preview": preview, "validation": validation, "preview_artifact_id": preview_record["artifact_id"], "validation_artifact_id": validation_record["artifact_id"], "model_calls": 0, "production_mutations": 0}}
            except WritebackPipelineError as exc:
                error = self._runtime_error(exc, task, "writeback_validation")
                self._fail(task, error, stage="writeback_validation")
                raise error from exc
            except RuntimeOrchestratorError as exc:
                error = self._post_approval_integrity_error(exc, task, "writeback_validation")
                self._fail(task, error, stage="writeback_validation")
                raise error from exc

    def writeback(
        self,
        task_id: str,
        *,
        story_id: str | None = None,
        state_delta_proposal: Mapping[str, Any] | None = None,
        simulate_crash_after: int | None = None,
    ) -> dict[str, Any]:
        value = self.store.load(task_id, story_id=story_id, recover=False)
        task = _task(value)
        state = RuntimeState(task["lifecycle"]["status"])
        if state == RuntimeState.WRITEBACK_COMMITTED:
            return self._already_committed(task)
        if state in {RuntimeState.USER_APPROVED, RuntimeState.WRITEBACK_PREPARED}:
            self.dry_run(task_id, story_id=str(task["identity"]["story_id"]), state_delta_proposal=state_delta_proposal)
            task = _task(self.store.load(task_id, story_id=str(task["identity"]["story_id"]), recover=False))
            state = RuntimeState(task["lifecycle"]["status"])
        if state != RuntimeState.WRITEBACK_VALIDATED:
            raise RuntimeOrchestratorError("WRITEBACK_PLAN_INVALID", "writeback commit requires WRITEBACK_VALIDATED", task_id=task_id, stage="writeback_commit")
        root = self._root(task)
        with RuntimeTaskLock(root, stale_after_seconds=self.stale_lock_seconds):
            task = _task(self.store.load(task_id, story_id=str(task["identity"]["story_id"]), recover=True))
            try:
                artifacts = _artifact_map(task)
                dependencies = self._dependencies(task)
                approval = self._read_artifact(task, self._record(artifacts, "approval"))
                records = dependencies["records"]
                values = dependencies["values"]
                validate_approved_draft_approval(
                    approval,
                    task_id=task_id,
                    identity=task["identity"],
                    approved_draft=task["active_draft"],
                    approved_content=str(values["approved_draft"]),
                    approval_request_sha256=str(records["approval_request"]["sha256"]),
                    release_evidence_sha256=str(records["release_evidence"]["sha256"]),
                )
                plan = self._read_artifact(task, self._record(artifacts, "writeback_plan"))
                validation = self._read_artifact(task, self._record(artifacts, "writeback_validation"))
            except WritebackPipelineError as exc:
                raise self._runtime_error(exc, task, "writeback_commit") from exc
            except RuntimeOrchestratorError as exc:
                raise self._post_approval_integrity_error(exc, task, "writeback_commit") from exc
            if validation.get("status") != "passed":
                raise RuntimeOrchestratorError("WRITEBACK_PLAN_INVALID", "writeback validation artifact is not PASS", task_id=task_id, stage="writeback_commit")
            for operation in plan.get("operations", []):
                target = _operation_target_path(operation, self.library_root, self.index_root, str(task["identity"]["story_id"]))
                actual_hash = sha256_bytes(target.read_bytes()) if target.is_file() else None
                if actual_hash != operation.get("expected_before_hash"):
                    raise RuntimeOrchestratorError(
                        "WRITEBACK_DEPENDENCY_CHANGED", "writeback target changed after dry-run",
                        task_id=task_id, stage="writeback_commit",
                        details={"target": operation.get("target"), "expected": operation.get("expected_before_hash"), "actual": actual_hash},
                    )
            current_manifest = production_manifest(self.library_root, self.index_root, str(task["identity"]["story_id"]))
            if current_manifest["manifest_sha256"] != plan["production_before"]["manifest_sha256"]:
                raise RuntimeOrchestratorError(
                    "WRITEBACK_PRODUCTION_CHANGED", "production manifest changed after dry-run",
                    task_id=task_id, stage="writeback_commit",
                    details={"expected": plan["production_before"]["manifest_sha256"], "actual": current_manifest["manifest_sha256"]},
                )
            transaction_id = str(plan["transaction_id"])
            transaction_root = _safe_child(root / "writeback-transactions" / transaction_id, root)
            value = transition_task({"runtime_task": task}, RuntimeState.WRITEBACK_COMMITTING, stage="writeback_commit", validator_result=validation)
            task = _task(value)
            task["safety"] = {
                "production_write_allowed": True,
                "runtime_index_allowed": False,
                "transaction_id": transaction_id,
                "authorized_target_paths": list(plan["authorized_targets"]),
                "expected_before_hashes": {str(row["target"]): row.get("expected_before_hash") for row in plan["operations"]},
            }
            self.store.commit({"runtime_task": task})
            try:
                stage_transaction(plan, transaction_root)
                journal = commit_staged_transaction(
                    plan, transaction_root=transaction_root, library_root=self.library_root, index_root=self.index_root,
                    simulate_crash_after=simulate_crash_after,
                )
                verification = verify_committed_writeback(plan, self.library_root, self.index_root)
                if verification["status"] != "passed":
                    raise WritebackPipelineError("WRITEBACK_TRANSACTION_FAILED", "post-commit verification failed", details=verification)
                return self._finalize_success(task_id, str(task["identity"]["story_id"]), plan, journal, verification)
            except SimulatedWritebackCrash:
                # Deliberately leave WRITEBACK_COMMITTING + live journal for resume recovery.
                raise
            except Exception as exc:
                error = exc if isinstance(exc, WritebackPipelineError) else WritebackPipelineError("WRITEBACK_TRANSACTION_FAILED", str(exc), details={"exception_type": type(exc).__name__})
                return self._rollback_and_fail(task_id, str(task["identity"]["story_id"]), plan, transaction_root, error)

    def recover(self, task_id: str, *, story_id: str | None = None) -> dict[str, Any]:
        value = self.store.load(task_id, story_id=story_id, recover=False)
        task = _task(value)
        state = RuntimeState(task["lifecycle"]["status"])
        if state == RuntimeState.WRITEBACK_COMMITTED:
            return self._already_committed(task)
        if state != RuntimeState.WRITEBACK_COMMITTING:
            return {"runtime_result": {"task_id": task_id, "status": state.value, "recovery_required": False, "model_calls": 0, "production_mutations": 0}}
        root = self._root(task)
        with RuntimeTaskLock(root, stale_after_seconds=self.stale_lock_seconds):
            task = _task(self.store.load(task_id, story_id=str(task["identity"]["story_id"]), recover=True))
            artifacts = _artifact_map(task)
            plan = self._read_artifact(task, self._record(artifacts, "writeback_plan"))
            transaction_root = _safe_child(root / "writeback-transactions" / str(plan["transaction_id"]), root)
            if transaction_effectively_complete(plan, transaction_root, self.library_root, self.index_root):
                journal = commit_staged_transaction(plan, transaction_root=transaction_root, library_root=self.library_root, index_root=self.index_root)
                verification = verify_committed_writeback(plan, self.library_root, self.index_root)
                if verification["status"] == "passed":
                    result = self._finalize_success(task_id, str(task["identity"]["story_id"]), plan, journal, verification)
                    result["runtime_result"]["crash_recovery"] = "completed_transaction"
                    return result
            return self._rollback_and_fail(
                task_id, str(task["identity"]["story_id"]), plan, transaction_root,
                WritebackPipelineError("WRITEBACK_TRANSACTION_FAILED", "incomplete transaction recovered by rollback"),
                recovery=True,
            )

    def _finalize_success(
        self,
        task_id: str,
        story_id: str,
        plan: Mapping[str, Any],
        journal: Mapping[str, Any],
        verification: Mapping[str, Any],
    ) -> dict[str, Any]:
        task = _task(self.store.load(task_id, story_id=story_id, recover=False))
        artifacts = _artifact_map(task)
        plan_record = self._record(artifacts, "writeback_plan")
        validation = {"status": "passed", "transaction_id": plan["transaction_id"]}
        self._append_artifact(task, stage="writeback_commit", artifact_type="transaction_journal", value=journal, validation=validation, source_artifacts=[str(plan_record["artifact_id"])])
        self._append_artifact(task, stage="writeback_commit", artifact_type="writeback_verification", value=verification, validation={"status": verification["status"]}, source_artifacts=[str(plan_record["artifact_id"])])
        report = {
            "result": "PASS",
            "task_id": task_id,
            "transaction_id": plan["transaction_id"],
            "approval_id": plan["approval_id"],
            "commit_result": "committed",
            "rollback": "not_required",
            "verification": copy.deepcopy(dict(verification)),
            "idempotency_key": {
                "approval_id": plan["approval_id"],
                "transaction_id": plan["transaction_id"],
                "approved_draft_sha256": plan["source_artifacts"].get("approved_draft_sha256", plan["source_artifacts"].get("revised_draft_sha256")),
            },
            "model_calls": 0,
            "completed_at": journal.get("completed_at"),
        }
        self._append_artifact(task, stage="writeback_commit", artifact_type="writeback_report", value=report, validation=validation, source_artifacts=[str(plan_record["artifact_id"])])
        task["safety"] = {"production_write_allowed": False, "runtime_index_allowed": False}
        value = self._checkpoint_and_transition(task, RuntimeState.WRITEBACK_COMMITTED, stage="writeback_commit", validation=validation)
        task = _task(value)
        task["lifecycle"]["completed_at"] = journal.get("completed_at")
        task["stop"] = {"reason": "WRITEBACK_COMMITTED", "stage": "writeback_commit", "code": "WRITEBACK_COMMITTED"}
        self.store.commit({"runtime_task": task})
        return {"runtime_result": {"task_id": task_id, "status": RuntimeState.WRITEBACK_COMMITTED.value, "transaction_id": plan["transaction_id"], "commit_result": "committed", "verification": verification, "model_calls": 0, "production_mutations": len(plan.get("operations", []))}}

    def _rollback_and_fail(
        self,
        task_id: str,
        story_id: str,
        plan: Mapping[str, Any],
        transaction_root: Path,
        cause: WritebackPipelineError,
        *,
        recovery: bool = False,
    ) -> dict[str, Any]:
        task = _task(self.store.load(task_id, story_id=story_id, recover=False))
        try:
            value = transition_task({"runtime_task": task}, RuntimeState.WRITEBACK_ROLLING_BACK, stage="writeback_rollback")
            task = _task(self.store.commit(value))
            journal = rollback_transaction(plan, transaction_root=transaction_root, library_root=self.library_root, index_root=self.index_root)
            validation = {"status": "passed", "manifest_restored": True}
            artifacts = _artifact_map(task)
            plan_record = self._record(artifacts, "writeback_plan")
            self._append_artifact(task, stage="writeback_rollback", artifact_type="transaction_journal", value=journal, validation=validation, source_artifacts=[str(plan_record["artifact_id"])])
            value = self._checkpoint_and_transition(task, RuntimeState.WRITEBACK_ROLLED_BACK, stage="writeback_rollback", validation=validation)
            task = _task(value)
            error = RuntimeOrchestratorError(
                "WRITEBACK_TRANSACTION_FAILED", str(cause), task_id=task_id, stage="writeback_commit",
                details={"cause_code": cause.code, "cause_details": cause.details, "rollback": journal.get("rollback"), "recovery": recovery},
            )
            self._fail(task, error, stage="writeback_commit")
            raise error
        except WritebackPipelineError as rollback_error:
            task = _task(self.store.load(task_id, story_id=story_id, recover=False))
            error = RuntimeOrchestratorError(
                "WRITEBACK_ROLLBACK_FAILED", str(rollback_error), task_id=task_id, stage="writeback_rollback",
                details={"cause_code": cause.code, "rollback_details": rollback_error.details},
            )
            self._fail(task, error, stage="writeback_rollback")
            raise error from rollback_error

    def _committed_transaction_ids(self, task: Mapping[str, Any]) -> list[str]:
        root = self._root(task) / "writeback-transactions"
        if not root.exists():
            return []
        return sorted(path.parent.name for path in root.glob("*/completion.marker") if path.is_file())

    def _already_committed(self, task: Mapping[str, Any]) -> dict[str, Any]:
        artifacts = _artifact_map(task)
        report: Mapping[str, Any] = {}
        record = artifacts.get("writeback_report")
        if isinstance(record, Mapping):
            value = self._read_artifact(task, record)
            report = value if isinstance(value, Mapping) else {}
        return {
            "runtime_result": {
                "task_id": task["task_id"],
                "status": RuntimeState.WRITEBACK_COMMITTED.value,
                "already_committed": True,
                "transaction_id": report.get("transaction_id"),
                "model_calls": 0,
                "production_mutations": 0,
                "duplicate_history_events": 0,
                "duplicate_state_changes": 0,
                "duplicate_index_entries": 0,
            }
        }
