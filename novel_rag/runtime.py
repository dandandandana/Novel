from __future__ import annotations

import copy
import ctypes
import dataclasses
import enum
import hashlib
import json
import os
import shutil
import socket
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping, Protocol, Sequence

import yaml

from .layout import runtime_task_root, runtime_tasks_root, stories_root, story_runtime_root, validate_story_id
from .drafts import (
    DRAFT_PRODUCERS,
    build_artifact_invalidation,
    build_author_edit_diff,
    draft_reference,
    normalize_draft_content,
    sha256_value,
)


RUNTIME_SCHEMA_VERSION = "runtime-task-v1.0"
RUNTIME_ERROR_VERSION = "runtime-error-v1.0"
RUNTIME_TERMINAL_REASON = "STOP_BEFORE_REVISION"


class RuntimeState(str, enum.Enum):
    CREATED = "CREATED"
    PLANNING = "PLANNING"
    RULER_RUNNING = "RULER_RUNNING"
    RULER_VALIDATED = "RULER_VALIDATED"
    JUDGMENT_RUNNING = "JUDGMENT_RUNNING"
    PLAN_VALIDATED = "PLAN_VALIDATED"
    SKELETON_RUNNING = "SKELETON_RUNNING"
    SKELETON_COVERAGE_VALIDATING = "SKELETON_COVERAGE_VALIDATING"
    SKELETON_VALIDATED = "SKELETON_VALIDATED"
    RENDERING_RUNNING = "RENDERING_RUNNING"
    RENDERING_COVERAGE_VALIDATING = "RENDERING_COVERAGE_VALIDATING"
    RENDERING_VALIDATED = "RENDERING_VALIDATED"
    AUDIT_RUNNING = "AUDIT_RUNNING"
    AUDIT_REPORT_VALIDATED = "AUDIT_REPORT_VALIDATED"
    REVISION_PLAN_VALIDATED = "REVISION_PLAN_VALIDATED"
    STOP_BEFORE_REVISION = "STOP_BEFORE_REVISION"
    REVISION_AUTHORIZED = "REVISION_AUTHORIZED"
    REVISING = "REVISING"
    REVISED_DRAFT_VALIDATED = "REVISED_DRAFT_VALIDATED"
    REAUDIT_RUNNING = "REAUDIT_RUNNING"
    REAUDIT_REPORT_VALIDATED = "REAUDIT_REPORT_VALIDATED"
    AWAITING_USER_APPROVAL = "AWAITING_USER_APPROVAL"
    USER_APPROVED = "USER_APPROVED"
    WRITEBACK_PREPARING = "WRITEBACK_PREPARING"
    WRITEBACK_PREPARED = "WRITEBACK_PREPARED"
    WRITEBACK_VALIDATING = "WRITEBACK_VALIDATING"
    WRITEBACK_VALIDATED = "WRITEBACK_VALIDATED"
    WRITEBACK_COMMITTING = "WRITEBACK_COMMITTING"
    WRITEBACK_ROLLING_BACK = "WRITEBACK_ROLLING_BACK"
    WRITEBACK_ROLLED_BACK = "WRITEBACK_ROLLED_BACK"
    WRITEBACK_COMMITTED = "WRITEBACK_COMMITTED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


SUCCESS_TRANSITIONS: dict[RuntimeState, tuple[RuntimeState, ...]] = {
    RuntimeState.CREATED: (RuntimeState.PLANNING,),
    RuntimeState.PLANNING: (RuntimeState.RULER_RUNNING,),
    RuntimeState.RULER_RUNNING: (RuntimeState.RULER_VALIDATED,),
    RuntimeState.RULER_VALIDATED: (RuntimeState.JUDGMENT_RUNNING,),
    RuntimeState.JUDGMENT_RUNNING: (RuntimeState.PLAN_VALIDATED,),
    RuntimeState.PLAN_VALIDATED: (RuntimeState.SKELETON_RUNNING,),
    RuntimeState.SKELETON_RUNNING: (RuntimeState.SKELETON_COVERAGE_VALIDATING,),
    RuntimeState.SKELETON_COVERAGE_VALIDATING: (RuntimeState.SKELETON_VALIDATED,),
    RuntimeState.SKELETON_VALIDATED: (RuntimeState.RENDERING_RUNNING,),
    RuntimeState.RENDERING_RUNNING: (RuntimeState.RENDERING_COVERAGE_VALIDATING,),
    RuntimeState.RENDERING_COVERAGE_VALIDATING: (RuntimeState.RENDERING_VALIDATED,),
    RuntimeState.RENDERING_VALIDATED: (RuntimeState.AUDIT_RUNNING,),
    RuntimeState.AUDIT_RUNNING: (RuntimeState.AUDIT_REPORT_VALIDATED,),
    RuntimeState.AUDIT_REPORT_VALIDATED: (RuntimeState.REVISION_PLAN_VALIDATED, RuntimeState.AWAITING_USER_APPROVAL),
    RuntimeState.REVISION_PLAN_VALIDATED: (RuntimeState.STOP_BEFORE_REVISION,),
    RuntimeState.STOP_BEFORE_REVISION: (RuntimeState.REVISION_AUTHORIZED, RuntimeState.AUDIT_RUNNING),
    RuntimeState.REVISION_AUTHORIZED: (RuntimeState.REVISING,),
    RuntimeState.REVISING: (RuntimeState.REVISED_DRAFT_VALIDATED,),
    RuntimeState.REVISED_DRAFT_VALIDATED: (RuntimeState.REAUDIT_RUNNING,),
    RuntimeState.REAUDIT_RUNNING: (RuntimeState.REAUDIT_REPORT_VALIDATED,),
    RuntimeState.REAUDIT_REPORT_VALIDATED: (RuntimeState.AWAITING_USER_APPROVAL,),
    RuntimeState.AWAITING_USER_APPROVAL: (RuntimeState.USER_APPROVED, RuntimeState.AUDIT_RUNNING),
    RuntimeState.USER_APPROVED: (RuntimeState.WRITEBACK_PREPARING,),
    RuntimeState.WRITEBACK_PREPARING: (RuntimeState.WRITEBACK_PREPARED,),
    RuntimeState.WRITEBACK_PREPARED: (RuntimeState.WRITEBACK_VALIDATING,),
    RuntimeState.WRITEBACK_VALIDATING: (RuntimeState.WRITEBACK_VALIDATED,),
    RuntimeState.WRITEBACK_VALIDATED: (RuntimeState.WRITEBACK_COMMITTING,),
    RuntimeState.WRITEBACK_COMMITTING: (RuntimeState.WRITEBACK_COMMITTED, RuntimeState.WRITEBACK_ROLLING_BACK),
    RuntimeState.WRITEBACK_ROLLING_BACK: (RuntimeState.WRITEBACK_ROLLED_BACK,),
}

VALIDATED_STATES = {
    RuntimeState.RULER_VALIDATED,
    RuntimeState.PLAN_VALIDATED,
    RuntimeState.SKELETON_VALIDATED,
    RuntimeState.RENDERING_VALIDATED,
    RuntimeState.AUDIT_REPORT_VALIDATED,
    RuntimeState.REVISION_PLAN_VALIDATED,
    RuntimeState.REVISING,
    RuntimeState.REVISED_DRAFT_VALIDATED,
    RuntimeState.REAUDIT_REPORT_VALIDATED,
    RuntimeState.AWAITING_USER_APPROVAL,
    RuntimeState.USER_APPROVED,
    RuntimeState.WRITEBACK_PREPARED,
    RuntimeState.WRITEBACK_VALIDATED,
    RuntimeState.WRITEBACK_ROLLED_BACK,
    RuntimeState.WRITEBACK_COMMITTED,
}
RUNNING_STATES = {
    RuntimeState.PLANNING,
    RuntimeState.RULER_RUNNING,
    RuntimeState.JUDGMENT_RUNNING,
    RuntimeState.SKELETON_RUNNING,
    RuntimeState.SKELETON_COVERAGE_VALIDATING,
    RuntimeState.RENDERING_RUNNING,
    RuntimeState.RENDERING_COVERAGE_VALIDATING,
    RuntimeState.AUDIT_RUNNING,
    RuntimeState.REVISING,
    RuntimeState.REAUDIT_RUNNING,
    RuntimeState.WRITEBACK_PREPARING,
    RuntimeState.WRITEBACK_VALIDATING,
    RuntimeState.WRITEBACK_COMMITTING,
    RuntimeState.WRITEBACK_ROLLING_BACK,
}
TERMINAL_STATES = {
    RuntimeState.STOP_BEFORE_REVISION,
    RuntimeState.AWAITING_USER_APPROVAL,
    RuntimeState.WRITEBACK_COMMITTED,
    RuntimeState.CANCELLED,
}

# GUI-facing queries consume this projection, but Runtime remains the owner of
# command legality. Keep the predicates beside the command implementations and
# never duplicate them in transport or presentation code.
RUNTIME_CAPABILITY_VERSION = "runtime-capabilities-v1.0"
RUNTIME_SNAPSHOT_VERSION = "runtime-snapshot-v1.0"


def runtime_command_capabilities(task_value: Mapping[str, Any]) -> list[dict[str, Any]]:
    task = _task(task_value)
    state = RuntimeState(str(task["lifecycle"]["status"]))
    stage = str(task["lifecycle"].get("current_stage") or "")
    definition = STAGE_REGISTRY.get(stage)
    retry_available = (
        state == RuntimeState.FAILED
        and definition is not None
        and definition.retry_policy != "never"
        and (definition.max_attempts is None or int(task["attempts"].get(stage, 0)) < definition.max_attempts)
    )
    resumable = state not in {
        RuntimeState.STOP_BEFORE_REVISION,
        RuntimeState.AWAITING_USER_APPROVAL,
        RuntimeState.USER_APPROVED,
        RuntimeState.WRITEBACK_PREPARED,
        RuntimeState.WRITEBACK_VALIDATED,
        RuntimeState.WRITEBACK_COMMITTING,
        RuntimeState.WRITEBACK_COMMITTED,
        RuntimeState.FAILED,
        RuntimeState.CANCELLED,
    }
    cancellable = state not in TERMINAL_STATES | {RuntimeState.FAILED}
    rows = (
        ("resume_task", resumable, False, ()),
        ("cancel_task", cancellable, True, ()),
        ("retry_task", retry_available, False, ("stage",)),
        (
            "authorize_revision",
            state == RuntimeState.STOP_BEFORE_REVISION,
            True,
            ("snapshot_token", "draft_sha256", "revision_plan_sha256", "authorized_action_ids"),
        ),
        (
            "approve_draft",
            state == RuntimeState.AWAITING_USER_APPROVAL,
            True,
            ("snapshot_token", "draft_sha256"),
        ),
        (
            "submit_author_edit",
            state in {RuntimeState.STOP_BEFORE_REVISION, RuntimeState.AWAITING_USER_APPROVAL},
            True,
            ("command_id", "expected_snapshot_token", "base_artifact_id", "base_draft_sha256", "edited_content"),
        ),
    )
    return [
        {
            "capability_version": RUNTIME_CAPABILITY_VERSION,
            "command": command,
            "available": available,
            "dangerous": dangerous,
            "required_fields": list(required_fields),
            "reason_code": None if available else "RUNTIME_COMMAND_NOT_AVAILABLE",
        }
        for command, available, dangerous, required_fields in rows
    ]


def runtime_snapshot(task_value: Mapping[str, Any]) -> dict[str, Any]:
    """Build a Core-owned deterministic snapshot without reading artifact bodies."""
    task = _task(task_value)
    artifacts = _artifact_map(task)
    checkpoint_rows = [row for row in task.get("checkpoints", []) if isinstance(row, Mapping)]
    checkpoint = checkpoint_rows[-1] if checkpoint_rows else None
    critical_types = (
        "rendered_draft", "revision_plan", "revision_authorization", "revised_draft", "author_edited_draft",
        "author-edit-diff", "artifact_invalidation", "approval_request",
        "reaudit_report", "approval", "writeback_plan", "writeback_validation",
        "writeback_preview", "state_delta_proposal", "transaction_journal",
        "writeback_verification", "writeback_report",
    )
    identities = {
        name: {
            "artifact_id": artifacts[name].get("artifact_id"),
            "artifact_type": artifacts[name].get("artifact_type"),
            "sha256": artifacts[name].get("sha256"),
            "status": artifacts[name].get("status"),
        }
        for name in critical_types if name in artifacts
    }
    state = RuntimeState(str(task["lifecycle"]["status"]))
    if "writeback_verification" in artifacts and artifacts["writeback_verification"].get("status") == "validated":
        effect = {
            "status": "commit_verified",
            "verification_id": artifacts["writeback_verification"].get("artifact_id"),
            "manifest_ref": f"artifact:{task['task_id']}:{artifacts['writeback_verification'].get('artifact_id')}",
        }
    elif "transaction_journal" in artifacts and artifacts["transaction_journal"].get("stage") == "writeback_rollback" and artifacts["transaction_journal"].get("status") == "validated":
        effect = {
            "status": "rollback_verified",
            "verification_id": artifacts["transaction_journal"].get("artifact_id"),
            "manifest_ref": f"artifact:{task['task_id']}:{artifacts['transaction_journal'].get('artifact_id')}",
        }
    elif state in {
        RuntimeState.WRITEBACK_PREPARING, RuntimeState.WRITEBACK_PREPARED,
        RuntimeState.WRITEBACK_VALIDATING, RuntimeState.WRITEBACK_VALIDATED,
        RuntimeState.WRITEBACK_COMMITTING, RuntimeState.WRITEBACK_ROLLING_BACK,
    }:
        effect = {"status": "pending_verification"}
    elif (
        not bool(task.get("safety", {}).get("production_write_allowed", False))
        and not any(name in artifacts for name in ("writeback_plan", "writeback_validation", "transaction_journal"))
        and not str(task.get("lifecycle", {}).get("current_stage") or "").startswith("writeback")
    ):
        effect = {"status": "verified_unchanged", "verification_id": task.get("identity_sha256")}
    else:
        effect = {"status": "unknown"}
    token_material = {
        "identity_sha256": task.get("identity_sha256"),
        "transaction_sequence": int(task.get("transaction_sequence", 0)),
        "state": state.value,
        "checkpoint_id": checkpoint.get("checkpoint_id") if checkpoint else None,
        "artifacts": identities,
        "active_draft": copy.deepcopy(task.get("active_draft")),
        "artifact_invalidations": copy.deepcopy(task.get("artifact_invalidations", [])),
    }
    return {
        "runtime_snapshot": {
            "schema_version": RUNTIME_SNAPSHOT_VERSION,
            "task_id": task["task_id"],
            "run_id": task.get("run_id"),
            "identity": copy.deepcopy(task["identity"]),
            "identity_sha256": task.get("identity_sha256"),
            "transaction_sequence": int(task.get("transaction_sequence", 0)),
            "state": state.value,
            "current_stage": task["lifecycle"].get("current_stage"),
            "checkpoint": copy.deepcopy(checkpoint),
            "artifact_identities": identities,
            "active_draft": copy.deepcopy(task.get("active_draft")),
            "capabilities": runtime_command_capabilities({"runtime_task": task}),
            "production_effect": effect,
            "snapshot_token": _sha256_bytes(_stable_json(token_material).encode("utf-8")),
            "updated_at": task["lifecycle"].get("updated_at"),
        }
    }


@dataclasses.dataclass(frozen=True)
class StageDefinition:
    stage_id: str
    running_state: RuntimeState
    validated_state: RuntimeState
    input_artifacts: tuple[str, ...]
    output_artifacts: tuple[str, ...]
    executor: str
    validator: str
    retry_policy: str = "failed_stage_only"
    resume_policy: str = "latest_valid_checkpoint"
    production_write_allowed: bool = False
    index_allowed: bool = False
    max_attempts: int | None = None


STAGE_REGISTRY: dict[str, StageDefinition] = {
    "ruler": StageDefinition(
        "ruler", RuntimeState.RULER_RUNNING, RuntimeState.RULER_VALIDATED,
        ("planning_request", "outline_stack", "resolved_outline_contract", "retrieved_context", "ruler_input"),
        ("execution_contract", "execution_contract_validation"), "ruler", "validate_execution_contract",
    ),
    "judgment": StageDefinition(
        "judgment", RuntimeState.JUDGMENT_RUNNING, RuntimeState.PLAN_VALIDATED,
        ("execution_contract", "writing_context", "judgment_input"),
        ("generation_plan", "generation_plan_validation", "planning_validation"), "judgment", "validate_generation_plan",
    ),
    "generator_skeleton": StageDefinition(
        "generator_skeleton", RuntimeState.SKELETON_RUNNING, RuntimeState.SKELETON_VALIDATED,
        ("resolved_outline_contract", "execution_contract", "generation_plan", "writing_context"),
        ("generator_input", "skeleton_draft", "skeleton_output", "draft_coverage_skeleton", "skeleton_validation"),
        "generator_skeleton", "validate_skeleton",
    ),
    "generator_rendering": StageDefinition(
        "generator_rendering", RuntimeState.RENDERING_RUNNING, RuntimeState.RENDERING_VALIDATED,
        ("generator_input", "skeleton_draft", "skeleton_output", "skeleton_validation"),
        ("rendered_draft", "rendering_output", "draft_coverage_rendering", "rendering_validation"),
        "generator_rendering", "validate_rendering",
    ),
    "audit": StageDefinition(
        "audit", RuntimeState.AUDIT_RUNNING, RuntimeState.AUDIT_REPORT_VALIDATED,
        ("rendering_output", "rendering_validation"),
        ("audit_input", "audit_report", "audit_report_validation"), "audit", "validate_audit_report",
    ),
    "revision_plan": StageDefinition(
        "revision_plan", RuntimeState.AUDIT_REPORT_VALIDATED, RuntimeState.REVISION_PLAN_VALIDATED,
        ("audit_report", "audit_input"), ("revision_plan", "revision_plan_validation"),
        "deterministic", "validate_revision_plan", retry_policy="deterministic_rebuild",
    ),
    "revision_preparation": StageDefinition(
        "revision_preparation", RuntimeState.REVISION_AUTHORIZED, RuntimeState.REVISING,
        ("audit_report", "revision_plan", "revision_authorization", "execution_contract", "generation_plan", "writing_context"),
        ("revision_execution_contract",), "deterministic", "validate_revision_execution_contract",
        retry_policy="deterministic_rebuild",
    ),
    "revision_execution": StageDefinition(
        "revision_execution", RuntimeState.REVISING, RuntimeState.REVISED_DRAFT_VALIDATED,
        ("audit_report", "revision_plan", "revision_authorization", "revision_execution_contract", "execution_contract", "generation_plan"),
        ("revised_draft", "revision_execution_report", "revision_diff", "revision_validation"),
        "reviser", "validate_revision_execution", retry_policy="explicit_retry", max_attempts=2,
    ),
    "reaudit": StageDefinition(
        "reaudit", RuntimeState.REAUDIT_RUNNING, RuntimeState.REAUDIT_REPORT_VALIDATED,
        ("revised_draft", "revision_diff", "audit_input", "audit_report", "revision_plan", "revision_execution_report", "execution_contract", "generation_plan"),
        ("reaudit_input", "reaudit_report", "reaudit_validation"),
        "reaudit", "validate_reaudit_report", retry_policy="explicit_retry", max_attempts=2,
    ),
    "approval_gate": StageDefinition(
        "approval_gate", RuntimeState.REAUDIT_REPORT_VALIDATED, RuntimeState.AWAITING_USER_APPROVAL,
        ("revised_draft", "revision_plan", "revision_diff", "revision_execution_report", "reaudit_report", "reaudit_validation"),
        ("approval_request",), "deterministic", "validate_approval_request",
        retry_policy="deterministic_rebuild",
    ),
    "audit_approval_gate": StageDefinition(
        "audit_approval_gate", RuntimeState.AUDIT_REPORT_VALIDATED, RuntimeState.AWAITING_USER_APPROVAL,
        ("audit_report", "audit_report_validation"),
        ("approval_request",), "deterministic", "validate_approval_request",
        retry_policy="deterministic_rebuild",
    ),
}

ATTEMPT_COUNTERS = (
    "planning", "ruler", "judgment", "generator_skeleton", "skeleton_coverage_repair",
    "generator_rendering", "rendering_coverage_repair", "audit", "revision_plan",
    "revision_authorization", "revision_preparation", "revision_execution", "reaudit", "approval_gate", "audit_approval_gate",
    "author_edit_submission",
    "user_approval", "writeback_preparation", "writeback_validation", "writeback_commit", "writeback_rollback",
)


class RuntimeErrorCode(str, enum.Enum):
    TASK_NOT_FOUND = "RUNTIME_TASK_NOT_FOUND"
    TASK_ALREADY_EXISTS = "RUNTIME_TASK_ALREADY_EXISTS"
    TASK_LOCKED = "RUNTIME_TASK_LOCKED"
    INVALID_STATE_TRANSITION = "RUNTIME_INVALID_STATE_TRANSITION"
    ARTIFACT_MISSING = "RUNTIME_ARTIFACT_MISSING"
    ARTIFACT_HASH_MISMATCH = "RUNTIME_ARTIFACT_HASH_MISMATCH"
    CHECKPOINT_INVALID = "RUNTIME_CHECKPOINT_INVALID"
    RESUME_BLOCKED = "RUNTIME_RESUME_BLOCKED"
    RETRY_BLOCKED = "RUNTIME_RETRY_BLOCKED"
    RETRY_DEPENDENCY_CHANGED = "RUNTIME_RETRY_DEPENDENCY_CHANGED"
    CANCELLED = "RUNTIME_CANCELLED"
    TRANSACTION_FAILED = "RUNTIME_TRANSACTION_FAILED"
    STAGE_FAILED = "RUNTIME_STAGE_FAILED"
    WORKSPACE_VIOLATION = "RUNTIME_WORKSPACE_VIOLATION"
    AUTHOR_EDIT_BASE_STALE = "AUTHOR_EDIT_BASE_STALE"
    COMMAND_ID_REUSE_CONFLICT = "COMMAND_ID_REUSE_CONFLICT"
    AUTHOR_EDIT_NO_CHANGES = "AUTHOR_EDIT_NO_CHANGES"


class RuntimeOrchestratorError(RuntimeError):
    def __init__(
        self,
        code: RuntimeErrorCode | str,
        message: str,
        *,
        stage: str | None = None,
        task_id: str | None = None,
        attempt: int | None = None,
        retryable: bool = False,
        source_ids: Sequence[str] = (),
        details: Mapping[str, Any] | None = None,
    ) -> None:
        self.code = str(code.value if isinstance(code, RuntimeErrorCode) else code)
        self.stage = stage
        self.task_id = task_id
        self.attempt = attempt
        self.retryable = retryable
        self.source_ids = list(source_ids)
        self.details = copy.deepcopy(dict(details or {}))
        super().__init__(message)

    def as_dict(self) -> dict[str, Any]:
        return {
            "runtime_error": {
                "version": RUNTIME_ERROR_VERSION,
                "code": self.code,
                "stage": self.stage,
                "task_id": self.task_id,
                "attempt": self.attempt,
                "retryable": self.retryable,
                "message": str(self),
                "source_ids": list(self.source_ids),
                "details": copy.deepcopy(self.details),
            }
        }


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _stable_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _identity_digest(identity: Mapping[str, Any]) -> str:
    required = ("story_id", "timeline_id", "task_id")
    if any(not identity.get(key) for key in required):
        raise RuntimeOrchestratorError(RuntimeErrorCode.WORKSPACE_VIOLATION, "runtime identity 缺少 story_id/timeline_id/task_id")
    return _sha256_bytes(_stable_json(dict(identity)).encode("utf-8"))


def _validator_passed(result: Mapping[str, Any]) -> bool:
    status = str(result.get("status", "")).lower()
    return status in {"passed", "pass", "valid"} or result.get("valid") is True


def validate_transition(current: RuntimeState, target: RuntimeState, validator_result: Mapping[str, Any] | None = None) -> None:
    if target in {RuntimeState.FAILED, RuntimeState.CANCELLED}:
        if current in TERMINAL_STATES:
            raise RuntimeOrchestratorError(RuntimeErrorCode.INVALID_STATE_TRANSITION, f"terminal state {current.value} cannot transition to {target.value}")
        return
    if target not in SUCCESS_TRANSITIONS.get(current, ()):
        raise RuntimeOrchestratorError(RuntimeErrorCode.INVALID_STATE_TRANSITION, f"illegal transition {current.value} -> {target.value}")
    if target in VALIDATED_STATES and (not isinstance(validator_result, Mapping) or not _validator_passed(validator_result)):
        raise RuntimeOrchestratorError(RuntimeErrorCode.INVALID_STATE_TRANSITION, f"{target.value} requires a passed formal validator result")


def new_runtime_task(
    request: Mapping[str, Any], *, run_id: str | None = None, executor: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    task_id = str(request.get("task_id") or request.get("request_id") or uuid.uuid4().hex)
    story_id = str(request.get("story_id") or "")
    validate_story_id(story_id)
    timeline_id = str(request.get("timeline_id") or "")
    if not timeline_id or any(part in timeline_id for part in ("/", "\\", "..")):
        raise RuntimeOrchestratorError(RuntimeErrorCode.WORKSPACE_VIOLATION, "invalid timeline_id", task_id=task_id)
    now = _utc_now()
    identity = {
        "story_id": story_id,
        "timeline_id": timeline_id,
        "volume": request.get("volume"),
        "chapter": request.get("chapter"),
        "scene": request.get("scene"),
        "task_type": request.get("task_type") or "chapter_generation",
        "task_id": task_id,
    }
    return {
        "runtime_task": {
            "schema_version": RUNTIME_SCHEMA_VERSION,
            "task_id": task_id,
            "run_id": run_id or uuid.uuid4().hex,
            "identity": identity,
            "identity_sha256": _identity_digest(identity),
            "request": copy.deepcopy(dict(request)),
            "lifecycle": {
                "status": RuntimeState.CREATED.value,
                "current_stage": None,
                "previous_stage": None,
                "created_at": now,
                "started_at": None,
                "updated_at": now,
                "completed_at": None,
            },
            "executor": copy.deepcopy(dict(executor or {})),
            "attempts": {key: 0 for key in ATTEMPT_COUNTERS},
            "artifacts": [],
            "active_draft": None,
            "artifact_invalidations": [],
            "command_receipts": {},
            "pending_stage": None,
            "checkpoints": [],
            "stop": {"reason": None, "stage": None, "code": None},
            "last_error": None,
            "safety": {"production_write_allowed": False, "runtime_index_allowed": False},
            "transaction_sequence": 0,
        }
    }


def _task(value: Mapping[str, Any]) -> dict[str, Any]:
    task = value.get("runtime_task")
    if not isinstance(task, Mapping):
        raise RuntimeOrchestratorError(RuntimeErrorCode.CHECKPOINT_INVALID, "runtime_task envelope missing")
    return copy.deepcopy(dict(task))


def _fsync_directory(path: Path) -> None:
    if os.name == "nt":
        return
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        _fsync_directory(path.parent)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _atomic_yaml(path: Path, value: Mapping[str, Any]) -> None:
    _atomic_write(path, yaml.safe_dump(dict(value), allow_unicode=True, sort_keys=False, width=120).encode("utf-8"))


def _safe_child(path: Path, root: Path) -> Path:
    actual_root = root.resolve()
    actual = path.resolve()
    try:
        actual.relative_to(actual_root)
    except ValueError as exc:
        raise RuntimeOrchestratorError(RuntimeErrorCode.WORKSPACE_VIOLATION, f"path escapes runtime workspace: {path}") from exc
    return actual


class RuntimeTaskLock:
    def __init__(self, task_root: Path, *, stale_after_seconds: int = 3600, owner: str | None = None) -> None:
        self.task_root = task_root
        self.path = task_root / "lock.yaml"
        self.stale_after_seconds = stale_after_seconds
        self.owner = owner or f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex}"
        self.acquired = False

    @staticmethod
    def _pid_alive(pid: int) -> bool:
        if pid <= 0:
            return False
        if os.name == "nt":
            # os.kill(pid, 0) is not a harmless existence probe on Windows: its
            # implementation may terminate the target process with exit code 0.
            # Query the process handle instead.
            process_query_limited_information = 0x1000
            still_active = 259
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
            if not handle:
                return False
            try:
                exit_code = ctypes.c_ulong()
                return bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))) and exit_code.value == still_active
            finally:
                kernel32.CloseHandle(handle)
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False

    def _stale(self, value: Mapping[str, Any]) -> bool:
        acquired = float(value.get("acquired_epoch", 0) or 0)
        pid = int(value.get("pid", 0) or 0)
        return (time.time() - acquired) > self.stale_after_seconds or not self._pid_alive(pid)

    def acquire(self) -> "RuntimeTaskLock":
        self.task_root.mkdir(parents=True, exist_ok=True)
        payload = {
            "runtime_lock": {
                "owner": self.owner,
                "pid": os.getpid(),
                "host": socket.gethostname(),
                "acquired_at": _utc_now(),
                "acquired_epoch": time.time(),
            }
        }
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    yaml.safe_dump(payload, handle, allow_unicode=True, sort_keys=False)
                    handle.flush()
                    os.fsync(handle.fileno())
                self.acquired = True
                return self
            except FileExistsError:
                try:
                    value = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
                    lock = value.get("runtime_lock", {}) if isinstance(value, Mapping) else {}
                except (OSError, yaml.YAMLError):
                    lock = {}
                if isinstance(lock, Mapping) and self._stale(lock):
                    self.path.unlink(missing_ok=True)
                    continue
                raise RuntimeOrchestratorError(RuntimeErrorCode.TASK_LOCKED, "runtime task is locked", details={"lock": copy.deepcopy(dict(lock)) if isinstance(lock, Mapping) else {}})
        raise RuntimeOrchestratorError(RuntimeErrorCode.TASK_LOCKED, "runtime task lock could not be acquired")

    def release(self) -> None:
        if not self.acquired:
            return
        try:
            value = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
            lock = value.get("runtime_lock", {}) if isinstance(value, Mapping) else {}
            if isinstance(lock, Mapping) and lock.get("owner") == self.owner:
                self.path.unlink(missing_ok=True)
        finally:
            self.acquired = False

    def __enter__(self) -> "RuntimeTaskLock":
        return self.acquire()

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.release()


class RuntimeStore:
    """Filesystem transaction store. task.yaml is the sole commit pointer."""

    def __init__(self, library_root: Path) -> None:
        self.library_root = library_root.resolve()

    def task_root(self, story_id: str, task_id: str) -> Path:
        return _safe_child(runtime_task_root(self.library_root, story_id, task_id), self.library_root)

    def create(self, task_value: Mapping[str, Any]) -> dict[str, Any]:
        task = _task(task_value)
        root = self.task_root(str(task["identity"]["story_id"]), str(task["task_id"]))
        manifest = root / "task.yaml"
        if manifest.exists():
            raise RuntimeOrchestratorError(RuntimeErrorCode.TASK_ALREADY_EXISTS, "runtime task already exists", task_id=str(task["task_id"]))
        root.mkdir(parents=True, exist_ok=True)
        for name in ("checkpoints", "attempts", "artifacts", "logs", "errors"):
            (root / name).mkdir(exist_ok=True)
        _atomic_yaml(root / "artifacts.yaml", {"artifacts": []})
        _atomic_yaml(manifest, {"runtime_task": task})
        return {"runtime_task": task}

    def find(self, task_id: str, *, story_id: str | None = None) -> Path:
        candidates: list[Path] = []
        if story_id:
            candidates = [self.task_root(story_id, task_id)]
        else:
            root = stories_root(self.library_root)
            if root.exists():
                candidates = [path for path in root.glob("*/runtime/tasks/*") if path.name == task_id]
        candidates = [path for path in candidates if (path / "task.yaml").is_file()]
        if len(candidates) != 1:
            raise RuntimeOrchestratorError(RuntimeErrorCode.TASK_NOT_FOUND, "runtime task not found or ambiguous", task_id=task_id, details={"matches": len(candidates)})
        return candidates[0]

    def load(self, task_id: str, *, story_id: str | None = None, recover: bool = False) -> dict[str, Any]:
        root = self.find(task_id, story_id=story_id)
        try:
            value = yaml.safe_load((root / "task.yaml").read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            raise RuntimeOrchestratorError(RuntimeErrorCode.TRANSACTION_FAILED, "cannot read runtime task", task_id=task_id) from exc
        task = _task(value if isinstance(value, Mapping) else {})
        if task.get("schema_version") != RUNTIME_SCHEMA_VERSION:
            raise RuntimeOrchestratorError(RuntimeErrorCode.CHECKPOINT_INVALID, "unsupported runtime task schema", task_id=task_id)
        if task.get("identity_sha256") != _identity_digest(task.get("identity", {})):
            raise RuntimeOrchestratorError(RuntimeErrorCode.CHECKPOINT_INVALID, "runtime task identity hash mismatch", task_id=task_id)
        if recover:
            self.recover(root, task)
        return {"runtime_task": task}

    def recover(self, root: Path, task: Mapping[str, Any]) -> None:
        for path in root.rglob("*.tmp"):
            path.unlink(missing_ok=True)
        # task.yaml is authoritative; repair the derived registry after an interrupted commit.
        expected = {"artifacts": copy.deepcopy(list(task.get("artifacts", [])))}
        try:
            stored = yaml.safe_load((root / "artifacts.yaml").read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            stored = None
        if stored != expected:
            _atomic_yaml(root / "artifacts.yaml", expected)

    def commit(self, task_value: Mapping[str, Any]) -> dict[str, Any]:
        task = _task(task_value)
        root = self.task_root(str(task["identity"]["story_id"]), str(task["task_id"]))
        if not (root / "task.yaml").is_file():
            raise RuntimeOrchestratorError(RuntimeErrorCode.TASK_NOT_FOUND, "runtime task not found", task_id=str(task["task_id"]))
        task["transaction_sequence"] = int(task.get("transaction_sequence", 0)) + 1
        task["lifecycle"]["updated_at"] = _utc_now()
        # Immutable checkpoint files and artifacts are already durable. Commit derived registry,
        # then atomically replace task.yaml last; load/recover always trusts task.yaml.
        _atomic_yaml(root / "artifacts.yaml", {"artifacts": copy.deepcopy(list(task.get("artifacts", [])))})
        _atomic_yaml(root / "task.yaml", {"runtime_task": task})
        return {"runtime_task": task}

    def write_artifact(
        self,
        task_value: Mapping[str, Any], *, stage: str, attempt: int, artifact_type: str,
        content: bytes, suffix: str = ".yaml", validator: str | None = None,
        validator_result: Mapping[str, Any] | None = None, source_artifacts: Sequence[str] = (),
        reuse_existing: bool = False, record_metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        task = _task(task_value)
        root = self.task_root(str(task["identity"]["story_id"]), str(task["task_id"]))
        target = _safe_child(root / "artifacts" / stage / f"attempt-{attempt:02d}" / f"{artifact_type}{suffix}", root)
        if target.exists():
            if not reuse_existing or target.read_bytes() != content:
                raise RuntimeOrchestratorError(RuntimeErrorCode.TRANSACTION_FAILED, "attempt artifact already exists", task_id=str(task["task_id"]), stage=stage, attempt=attempt)
        else:
            _atomic_write(target, content)
        digest = _sha256_bytes(content)
        relative = target.relative_to(root).as_posix()
        identity_material = {"path": relative, "sha256": digest, "stage": stage, "identity": task["identity"]}
        artifact_id = _sha256_bytes(_stable_json(identity_material).encode("utf-8"))
        now = _utc_now()
        record = {
            "artifact_id": artifact_id,
            "artifact_type": artifact_type,
            "stage": stage,
            "path": relative,
            "sha256": digest,
            "status": "validated" if validator_result is not None and _validator_passed(validator_result) else "created",
            "created_at": now,
            "validated_at": now if validator_result is not None and _validator_passed(validator_result) else None,
            "validator": validator,
            "validator_result": copy.deepcopy(dict(validator_result or {})),
            "attempt": attempt,
            "source_artifacts": list(source_artifacts),
            "runtime_only": True,
        }
        if record_metadata:
            record["metadata"] = copy.deepcopy(dict(record_metadata))
        return record

    def verify_artifact(self, task_value: Mapping[str, Any], artifact: Mapping[str, Any]) -> None:
        task = _task(task_value)
        root = self.task_root(str(task["identity"]["story_id"]), str(task["task_id"]))
        path = _safe_child(root / str(artifact.get("path", "")), root)
        if not path.is_file():
            raise RuntimeOrchestratorError(RuntimeErrorCode.ARTIFACT_MISSING, "runtime artifact missing", task_id=str(task["task_id"]), stage=str(artifact.get("stage") or ""), source_ids=[str(artifact.get("artifact_id") or "")])
        actual = _sha256_bytes(path.read_bytes())
        if actual != artifact.get("sha256"):
                raise RuntimeOrchestratorError(RuntimeErrorCode.ARTIFACT_HASH_MISMATCH, "runtime artifact hash mismatch", task_id=str(task["task_id"]), stage=str(artifact.get("stage") or ""), source_ids=[str(artifact.get("artifact_id") or "")], details={"expected": artifact.get("sha256"), "actual": actual})
        identity_material = {
            "path": str(artifact.get("path")),
            "sha256": str(artifact.get("sha256")),
            "stage": str(artifact.get("stage")),
            "identity": task["identity"],
        }
        expected_id = _sha256_bytes(_stable_json(identity_material).encode("utf-8"))
        if artifact.get("artifact_id") != expected_id:
            raise RuntimeOrchestratorError(
                RuntimeErrorCode.ARTIFACT_HASH_MISMATCH,
                "runtime artifact identity binding mismatch",
                task_id=str(task["task_id"]),
                stage=str(artifact.get("stage") or ""),
                source_ids=[str(artifact.get("artifact_id") or "")],
                details={"expected_artifact_id": expected_id},
            )

    def read_artifact(self, task_value: Mapping[str, Any], artifact: Mapping[str, Any]) -> Any:
        task = _task(task_value)
        self.verify_artifact({"runtime_task": task}, artifact)
        root = self.task_root(str(task["identity"]["story_id"]), str(task["task_id"]))
        path = _safe_child(root / str(artifact["path"]), root)
        if path.suffix.lower() in {".yaml", ".yml"}:
            loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
            return loaded if loaded is not None else {}
        if path.suffix.lower() == ".json":
            return json.loads(path.read_text(encoding="utf-8"))
        return path.read_text(encoding="utf-8")

    def resolve_active_draft(self, task_value: Mapping[str, Any]) -> dict[str, Any]:
        task = _task(task_value)
        record = resolve_active_draft_record({"runtime_task": task})
        return {
            "reference": copy.deepcopy(dict(task["active_draft"])),
            "record": copy.deepcopy(record),
            "content": self.read_artifact({"runtime_task": task}, record),
        }

    def checkpoint(self, task_value: Mapping[str, Any], state: RuntimeState, artifact_ids: Sequence[str]) -> dict[str, Any]:
        task = _task(task_value)
        known = {str(row.get("artifact_id")): row for row in task.get("artifacts", []) if isinstance(row, Mapping)}
        selected: list[dict[str, Any]] = []
        for artifact_id in artifact_ids:
            artifact = known.get(artifact_id)
            if not artifact or artifact.get("status") != "validated" or not _validator_passed(artifact.get("validator_result", {})):
                raise RuntimeOrchestratorError(RuntimeErrorCode.CHECKPOINT_INVALID, "checkpoint references an unvalidated artifact", task_id=str(task["task_id"]), source_ids=[artifact_id])
            self.verify_artifact({"runtime_task": task}, artifact)
            selected.append({"artifact_id": artifact_id, "sha256": artifact["sha256"], "path": artifact["path"]})
        checkpoint = {
            "checkpoint_id": f"{state.value.lower()}-{len(task.get('checkpoints', [])) + 1:03d}",
            "state": state.value,
            "identity_sha256": task["identity_sha256"],
            "artifacts": selected,
            "created_at": _utc_now(),
            "transaction_sequence": int(task.get("transaction_sequence", 0)) + 1,
        }
        root = self.task_root(str(task["identity"]["story_id"]), str(task["task_id"]))
        _atomic_yaml(root / "checkpoints" / f"{checkpoint['checkpoint_id']}.yaml", {"checkpoint": checkpoint})
        return checkpoint

    def validate_checkpoint(self, task_value: Mapping[str, Any], checkpoint: Mapping[str, Any]) -> None:
        task = _task(task_value)
        if checkpoint.get("identity_sha256") != task.get("identity_sha256"):
            raise RuntimeOrchestratorError(RuntimeErrorCode.CHECKPOINT_INVALID, "checkpoint identity mismatch", task_id=str(task["task_id"]))
        known = {str(row.get("artifact_id")): row for row in task.get("artifacts", []) if isinstance(row, Mapping)}
        for reference in checkpoint.get("artifacts", []):
            if not isinstance(reference, Mapping):
                raise RuntimeOrchestratorError(RuntimeErrorCode.CHECKPOINT_INVALID, "invalid checkpoint artifact reference", task_id=str(task["task_id"]))
            artifact = known.get(str(reference.get("artifact_id")))
            if not artifact or artifact.get("sha256") != reference.get("sha256"):
                raise RuntimeOrchestratorError(RuntimeErrorCode.CHECKPOINT_INVALID, "checkpoint artifact binding mismatch", task_id=str(task["task_id"]))
            self.verify_artifact({"runtime_task": task}, artifact)

    def request_cancel(self, task_value: Mapping[str, Any]) -> Path:
        task = _task(task_value)
        root = self.task_root(str(task["identity"]["story_id"]), str(task["task_id"]))
        path = root / "cancel-request.yaml"
        if not path.exists():
            _atomic_yaml(path, {"cancel_request": {"task_id": task["task_id"], "requested_at": _utc_now()}})
        return path

    def cancel_requested(self, task_value: Mapping[str, Any]) -> bool:
        task = _task(task_value)
        root = self.task_root(str(task["identity"]["story_id"]), str(task["task_id"]))
        return (root / "cancel-request.yaml").is_file()

    def reconcile_subattempt_counters(self, task_value: Mapping[str, Any]) -> dict[str, Any]:
        """Rebuild repair counters only from immutable, stage-local request evidence."""
        task = _task(task_value)
        root = self.task_root(str(task["identity"]["story_id"]), str(task["task_id"]))
        evidence = {
            "skeleton_coverage_repair": list(
                (root / "attempts" / "generator_skeleton").glob("attempt-*/coverage-repair-request-attempt-02.yaml")
            ),
            "rendering_coverage_repair": list(
                (root / "attempts" / "generator_rendering").glob("attempt-*/coverage-repair-request-rendering-attempt-02.yaml")
            ),
        }
        changed = False
        for counter, paths in evidence.items():
            count = len([path for path in paths if path.is_file()])
            current = int(task.get("attempts", {}).get(counter, 0))
            if count < current:
                raise RuntimeOrchestratorError(
                    RuntimeErrorCode.TRANSACTION_FAILED,
                    "repair attempt evidence is missing",
                    task_id=str(task["task_id"]),
                    details={"counter": counter, "manifest": current, "evidence": count},
                )
            if count != current:
                task["attempts"][counter] = count
                changed = True
        if not changed:
            return {"runtime_task": task, "reconciled": False}
        committed = self.commit({"runtime_task": task})
        committed["reconciled"] = True
        committed["evidence"] = {key: [str(path) for path in paths] for key, paths in evidence.items()}
        return committed

    def list_tasks(self, *, story_id: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        roots: Iterable[Path]
        if story_id:
            roots = runtime_tasks_root(self.library_root, story_id).glob("*")
        else:
            base = stories_root(self.library_root)
            roots = base.glob("*/runtime/tasks/*") if base.exists() else ()
        rows: list[dict[str, Any]] = []
        for root in roots:
            manifest = root / "task.yaml"
            if not manifest.is_file():
                continue
            try:
                value = yaml.safe_load(manifest.read_text(encoding="utf-8"))
                task = _task(value if isinstance(value, Mapping) else {})
            except Exception:
                continue
            if status and task.get("lifecycle", {}).get("status") != status:
                continue
            identity = task.get("identity", {})
            rows.append({
                "run_id": task.get("run_id"), "task_id": task.get("task_id"),
                "story": identity.get("story_id"),
                "coordinate": {key: identity.get(key) for key in ("timeline_id", "volume", "chapter", "scene")},
                "status": task.get("lifecycle", {}).get("status"),
                "current_stage": task.get("lifecycle", {}).get("current_stage"),
                "updated_at": task.get("lifecycle", {}).get("updated_at"),
            })
        return sorted(rows, key=lambda row: str(row.get("updated_at") or ""), reverse=True)

    def resolve_active_task(
        self,
        *,
        story_id: str,
        timeline_id: str,
        volume: int | None,
        chapter: int | None,
        scene: int | None = None,
    ) -> dict[str, Any]:
        """Resolve chapter activity without using timestamps as authority.

        Non-historical tasks take precedence over failed history. More than one
        candidate at the same precedence is explicitly ambiguous.
        """
        matching = [
            row for row in self.list_tasks(story_id=story_id)
            if row.get("coordinate", {}).get("timeline_id") == timeline_id
            and row.get("coordinate", {}).get("volume") == volume
            and row.get("coordinate", {}).get("chapter") == chapter
            and (scene is None or row.get("coordinate", {}).get("scene") == scene)
        ]
        historical = {RuntimeState.CANCELLED.value, RuntimeState.WRITEBACK_COMMITTED.value}
        primary = [row for row in matching if row.get("status") not in historical | {RuntimeState.FAILED.value}]
        candidates = primary if primary else [row for row in matching if row.get("status") == RuntimeState.FAILED.value]
        if len(candidates) > 1:
            raise RuntimeOrchestratorError(
                "ACTIVE_TASK_AMBIGUOUS",
                "Runtime cannot uniquely resolve the active task for this chapter",
                details={
                    "story_id": story_id,
                    "timeline_id": timeline_id,
                    "volume": volume,
                    "chapter": chapter,
                    "candidate_task_ids": sorted(str(row.get("task_id")) for row in candidates),
                },
            )
        return {
            "active_task": {
                "story_id": story_id,
                "timeline_id": timeline_id,
                "volume": volume,
                "chapter": chapter,
                "task_id": candidates[0].get("task_id") if candidates else None,
                "resolution": "unique" if candidates else "none",
            }
        }


def transition_task(task_value: Mapping[str, Any], target: RuntimeState, *, stage: str | None = None, validator_result: Mapping[str, Any] | None = None) -> dict[str, Any]:
    task = _task(task_value)
    lifecycle = task["lifecycle"]
    current = RuntimeState(str(lifecycle["status"]))
    validate_transition(current, target, validator_result)
    now = _utc_now()
    lifecycle["previous_stage"] = lifecycle.get("current_stage")
    lifecycle["current_stage"] = stage
    lifecycle["status"] = target.value
    lifecycle["updated_at"] = now
    if lifecycle.get("started_at") is None and target != RuntimeState.CREATED:
        lifecycle["started_at"] = now
    if target == RuntimeState.STOP_BEFORE_REVISION:
        lifecycle["completed_at"] = now
        task["stop"] = {"reason": RUNTIME_TERMINAL_REASON, "stage": "revision_plan", "code": RUNTIME_TERMINAL_REASON}
    elif target == RuntimeState.AWAITING_USER_APPROVAL:
        lifecycle["completed_at"] = now
        task["stop"] = {"reason": "AWAITING_USER_APPROVAL", "stage": "approval_gate", "code": "AWAITING_USER_APPROVAL"}
    elif target == RuntimeState.USER_APPROVED:
        lifecycle["completed_at"] = None
        task["stop"] = {"reason": None, "stage": None, "code": None}
    elif target == RuntimeState.WRITEBACK_COMMITTED:
        lifecycle["completed_at"] = now
        task["stop"] = {"reason": "WRITEBACK_COMMITTED", "stage": "writeback_commit", "code": "WRITEBACK_COMMITTED"}
    elif target == RuntimeState.CANCELLED:
        lifecycle["completed_at"] = now
        task["stop"] = {"reason": "cancelled", "stage": stage, "code": RuntimeErrorCode.CANCELLED.value}
    return {"runtime_task": task}


@dataclasses.dataclass(frozen=True)
class ArtifactPayload:
    value: Any
    suffix: str = ".yaml"

    def bytes(self) -> bytes:
        if isinstance(self.value, bytes):
            return self.value
        if isinstance(self.value, str):
            return self.value.encode("utf-8")
        if self.suffix in {".json", ".jsonl"}:
            return (json.dumps(self.value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        return yaml.safe_dump(self.value, allow_unicode=True, sort_keys=False, width=120).encode("utf-8")


@dataclasses.dataclass(frozen=True)
class StageOutcome:
    artifacts: Mapping[str, ArtifactPayload | Any]
    validation: Mapping[str, Any]
    raw_response: Any = None
    parsed_response: Any = None
    canonicalized_response: Any = None
    executor: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    subattempts: Mapping[str, int] = dataclasses.field(default_factory=dict)


class RuntimeStageDriver(Protocol):
    def execute(
        self,
        stage_id: str,
        task: Mapping[str, Any],
        artifacts: Mapping[str, Mapping[str, Any]],
        attempt_root: Path,
    ) -> StageOutcome:
        ...


WritebackRecoverer = Callable[[str, str], Mapping[str, Any]]


STAGE_SEQUENCE = (
    "ruler", "judgment", "generator_skeleton", "generator_rendering", "audit", "revision_plan",
    "revision_preparation", "revision_execution", "reaudit", "approval_gate",
)
CHECKPOINT_ORDER = {
    RuntimeState.RULER_VALIDATED: 1,
    RuntimeState.PLAN_VALIDATED: 2,
    RuntimeState.SKELETON_VALIDATED: 3,
    RuntimeState.RENDERING_VALIDATED: 4,
    RuntimeState.AUDIT_REPORT_VALIDATED: 5,
    RuntimeState.REVISION_PLAN_VALIDATED: 6,
    RuntimeState.REVISION_AUTHORIZED: 7,
    RuntimeState.REVISING: 8,
    RuntimeState.REVISED_DRAFT_VALIDATED: 9,
    RuntimeState.REAUDIT_REPORT_VALIDATED: 10,
    RuntimeState.AWAITING_USER_APPROVAL: 11,
    RuntimeState.USER_APPROVED: 12,
    RuntimeState.WRITEBACK_PREPARED: 13,
    RuntimeState.WRITEBACK_VALIDATED: 14,
    RuntimeState.WRITEBACK_ROLLED_BACK: 15,
    RuntimeState.WRITEBACK_COMMITTED: 16,
}


def _invalidated_artifact_ids(task: Mapping[str, Any]) -> set[str]:
    invalidated: set[str] = set()
    for row in task.get("artifact_invalidations", []):
        if isinstance(row, Mapping):
            invalidated.update(str(value) for value in row.get("invalidated_artifact_ids", []) if value)
    return invalidated


def _artifact_records_by_id(task: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    return {
        str(row.get("artifact_id")): row
        for row in task.get("artifacts", [])
        if isinstance(row, Mapping) and row.get("artifact_id")
    }


def _artifact_map(task: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    latest: dict[str, Mapping[str, Any]] = {}
    invalidated = _invalidated_artifact_ids(task)
    for row in task.get("artifacts", []):
        if (
            isinstance(row, Mapping)
            and row.get("status") == "validated"
            and str(row.get("artifact_id")) not in invalidated
        ):
            current = latest.get(str(row.get("artifact_type")))
            if current is None or int(row.get("attempt", 0)) >= int(current.get("attempt", 0)):
                latest[str(row.get("artifact_type"))] = row
    return latest


def resolve_active_draft_record(task_value: Mapping[str, Any]) -> dict[str, Any]:
    """Resolve the exact task-owned active draft reference without heuristics."""

    task = _task(task_value)
    reference = task.get("active_draft")
    if not isinstance(reference, Mapping):
        raise RuntimeOrchestratorError(
            "ACTIVE_DRAFT_MISSING",
            "Runtime task has no authoritative active draft",
            task_id=str(task["task_id"]),
        )
    artifact_id = str(reference.get("artifact_id") or "")
    record = _artifact_records_by_id(task).get(artifact_id)
    if not isinstance(record, Mapping) or artifact_id in _invalidated_artifact_ids(task):
        raise RuntimeOrchestratorError(
            "ACTIVE_DRAFT_INVALID",
            "active draft artifact is missing or invalidated",
            task_id=str(task["task_id"]),
            source_ids=[artifact_id],
        )
    artifact_type = str(record.get("artifact_type") or "")
    expected_producer = DRAFT_PRODUCERS.get(artifact_type)
    mismatched = (
        record.get("status") != "validated"
        or reference.get("artifact_type") != artifact_type
        or reference.get("sha256") != record.get("sha256")
        or reference.get("producer") != expected_producer
    )
    if mismatched:
        raise RuntimeOrchestratorError(
            "ACTIVE_DRAFT_INVALID",
            "active draft reference does not match its registered artifact",
            task_id=str(task["task_id"]),
            source_ids=[artifact_id],
        )
    return copy.deepcopy(dict(record))


def _active_validated_artifact_ids(task: Mapping[str, Any]) -> list[str]:
    return [str(row["artifact_id"]) for row in _artifact_map(task).values()]


_AUTHOR_EDIT_DOWNSTREAM_TYPES = {
    "audit_input", "audit_input_validation", "audit_report", "audit_report_validation",
    "revision_plan", "revision_plan_validation", "revision_authorization",
    "revision_execution_contract", "revised_draft", "revision_execution_report",
    "revision_diff", "revision_validation", "reaudit_input", "reaudit_report",
    "reaudit_validation", "approval_request", "approval",
}


def _downstream_artifact_ids(task: Mapping[str, Any], base_artifact_id: str) -> list[str]:
    descendants: set[str] = set()
    changed = True
    rows = [row for row in task.get("artifacts", []) if isinstance(row, Mapping)]
    while changed:
        changed = False
        parents = {base_artifact_id, *descendants}
        for row in rows:
            artifact_id = str(row.get("artifact_id") or "")
            if (
                artifact_id
                and artifact_id not in descendants
                and str(row.get("artifact_type") or "") in _AUTHOR_EDIT_DOWNSTREAM_TYPES
                and any(str(source) in parents for source in row.get("source_artifacts", []))
            ):
                descendants.add(artifact_id)
                changed = True
    # The active lifecycle decisions (audit/plan/authorization/re-audit/approval)
    # are also draft-dependent even when they are ancestors of a revised draft.
    # Draft artifacts themselves remain intact as lineage nodes.
    for artifact_type, row in _artifact_map(task).items():
        if artifact_type in _AUTHOR_EDIT_DOWNSTREAM_TYPES and artifact_type not in {"revised_draft"}:
            artifact_id = str(row.get("artifact_id") or "")
            if artifact_id and artifact_id != base_artifact_id:
                descendants.add(artifact_id)
    already_invalidated = _invalidated_artifact_ids(task)
    return [
        str(row["artifact_id"])
        for row in rows
        if str(row.get("artifact_id") or "") in descendants
        and str(row.get("artifact_id") or "") not in already_invalidated
    ]


def _attempt_payload(value: Any) -> bytes:
    if isinstance(value, bytes):
        return value
    if isinstance(value, str):
        return value.encode("utf-8")
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n").encode("utf-8")


class RuntimeOrchestrator:
    def __init__(
        self,
        library_root: Path,
        driver: RuntimeStageDriver,
        *,
        index_root: Path | None = None,
        stale_lock_seconds: int = 3600,
        writeback_recoverer: WritebackRecoverer | None = None,
    ) -> None:
        self.store = RuntimeStore(library_root)
        self.index_root = (index_root or (library_root / "index")).resolve()
        self.driver = driver
        self.stale_lock_seconds = stale_lock_seconds
        self.writeback_recoverer = writeback_recoverer

    def start(
        self, request: Mapping[str, Any], *, run_id: str | None = None,
        executor: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        value = new_runtime_task(request, run_id=run_id, executor=executor)
        value = self.store.create(value)
        task = _task(value)
        root = self.store.task_root(str(task["identity"]["story_id"]), str(task["task_id"]))
        with RuntimeTaskLock(root, stale_after_seconds=self.stale_lock_seconds):
            value = transition_task(value, RuntimeState.PLANNING, stage="planning")
            task = _task(value)
            task["attempts"]["planning"] = 1
            value = {"runtime_task": task}
            value = self.store.commit(value)
            return self._advance(value)

    def resume(self, task_id: str, *, story_id: str | None = None) -> dict[str, Any]:
        value = self.store.load(task_id, story_id=story_id, recover=False)
        task = _task(value)
        state = RuntimeState(task["lifecycle"]["status"])
        if state == RuntimeState.STOP_BEFORE_REVISION and not task.get("pending_stage"):
            return {
                "runtime_result": {
                    "task_id": task_id,
                    "status": state.value,
                    "already_at_terminal_boundary": True,
                    "model_calls": 0,
                    "files_modified": False,
                }
            }
        if state == RuntimeState.AWAITING_USER_APPROVAL and not task.get("pending_stage"):
            return {
                "runtime_result": {
                    "task_id": task_id,
                    "status": state.value,
                    "already_awaiting_user_approval": True,
                    "model_calls": 0,
                    "files_modified": False,
                }
            }
        if state in {RuntimeState.WRITEBACK_COMMITTED, RuntimeState.WRITEBACK_COMMITTING}:
            if self.writeback_recoverer is None:
                raise RuntimeOrchestratorError(
                    "WRITEBACK_RECOVERY_UNAVAILABLE",
                    "writeback recoverer is not configured",
                    task_id=task_id,
                    stage="writeback_recovery",
                )
            return self.writeback_recoverer(task_id, str(task["identity"]["story_id"]))
        if state in {RuntimeState.USER_APPROVED, RuntimeState.WRITEBACK_PREPARED, RuntimeState.WRITEBACK_VALIDATED}:
            return {
                "runtime_result": {
                    "task_id": task_id,
                    "status": state.value,
                    "writeback_boundary": True,
                    "model_calls": 0,
                    "files_modified": False,
                }
            }
        if state == RuntimeState.CANCELLED:
            raise RuntimeOrchestratorError(RuntimeErrorCode.CANCELLED, "cancelled task cannot resume", task_id=task_id)
        if state == RuntimeState.FAILED:
            raise RuntimeOrchestratorError(RuntimeErrorCode.RESUME_BLOCKED, "failed task requires retry, not resume", task_id=task_id, details={"last_error": task.get("last_error")})
        root = self.store.task_root(str(task["identity"]["story_id"]), task_id)
        with RuntimeTaskLock(root, stale_after_seconds=self.stale_lock_seconds):
            value = self.store.load(task_id, story_id=str(task["identity"]["story_id"]), recover=True)
            value = self._rollback_uncommitted_running_state(value)
            self._validate_latest_checkpoint(value)
            return self._advance(value)

    def authorize_revision(
        self,
        task_id: str,
        *,
        authorized_action_ids: Sequence[str],
        story_id: str | None = None,
    ) -> dict[str, Any]:
        from . import revision as revision_module

        value = self.store.load(task_id, story_id=story_id, recover=False)
        task = _task(value)
        if RuntimeState(task["lifecycle"]["status"]) != RuntimeState.STOP_BEFORE_REVISION:
            raise RuntimeOrchestratorError(
                "REVISION_AUTHORIZATION_REQUIRED",
                "revision authorization is only accepted at STOP_BEFORE_REVISION",
                task_id=task_id,
                stage="revision_authorization",
            )
        root = self.store.task_root(str(task["identity"]["story_id"]), task_id)
        with RuntimeTaskLock(root, stale_after_seconds=self.stale_lock_seconds):
            value = self.store.load(task_id, story_id=str(task["identity"]["story_id"]), recover=True)
            task = _task(value)
            if RuntimeState(task["lifecycle"]["status"]) != RuntimeState.STOP_BEFORE_REVISION:
                raise RuntimeOrchestratorError(RuntimeErrorCode.RETRY_BLOCKED, "revision authorization state changed while acquiring task lock", task_id=task_id, stage="revision_authorization")
            checkpoint = self._validate_latest_checkpoint(value)
            if checkpoint is None or checkpoint.get("state") != RuntimeState.REVISION_PLAN_VALIDATED.value:
                raise RuntimeOrchestratorError(RuntimeErrorCode.CHECKPOINT_INVALID, "revision authorization requires REVISION_PLAN_VALIDATED checkpoint", task_id=task_id, stage="revision_authorization")
            artifacts = _artifact_map(task)
            required = ("revision_plan", "revision_plan_validation")
            self._verify_stage_dependencies(
                value,
                StageDefinition(
                    "revision_authorization", RuntimeState.STOP_BEFORE_REVISION, RuntimeState.REVISION_AUTHORIZED,
                    required, ("revision_authorization",), "deterministic", "validate_revision_authorization",
                    retry_policy="never",
                ),
                artifacts,
            )
            checkpoint_ids = {str(row.get("artifact_id")) for row in checkpoint.get("artifacts", []) if isinstance(row, Mapping)}
            if any(str(artifacts[name].get("artifact_id")) not in checkpoint_ids for name in required):
                raise RuntimeOrchestratorError(RuntimeErrorCode.CHECKPOINT_INVALID, "revision authorization dependency is not checkpoint-bound", task_id=task_id, stage="revision_authorization")
            active_record = resolve_active_draft_record({"runtime_task": task})
            self.store.verify_artifact({"runtime_task": task}, active_record)
            if str(active_record.get("artifact_id")) not in checkpoint_ids:
                raise RuntimeOrchestratorError(RuntimeErrorCode.CHECKPOINT_INVALID, "active draft is not checkpoint-bound", task_id=task_id, stage="revision_authorization")
            def artifact_value(name: str) -> Any:
                path = _safe_child(root / str(artifacts[name]["path"]), root)
                data = path.read_bytes()
                if path.suffix in {".yaml", ".yml"}:
                    return yaml.safe_load(data.decode("utf-8"))
                if path.suffix == ".json":
                    return json.loads(data.decode("utf-8"))
                return data.decode("utf-8")
            revision_plan = artifact_value("revision_plan")
            try:
                authorization = revision_module.build_revision_authorization(
                    task_id=task_id,
                    identity=task["identity"],
                    revision_plan=revision_plan,
                    revision_plan_sha256=str(artifacts["revision_plan"]["sha256"]),
                    source_rendered_draft_sha256=str(active_record["sha256"]),
                    authorized_action_ids=authorized_action_ids,
                )
                validation = revision_module.validate_revision_authorization(
                    authorization,
                    task_id=task_id,
                    identity=task["identity"],
                    revision_plan=revision_plan,
                    revision_plan_sha256=str(artifacts["revision_plan"]["sha256"]),
                    source_rendered_draft_sha256=str(active_record["sha256"]),
                )
            except revision_module.RevisionPipelineError as exc:
                raise RuntimeOrchestratorError(
                    exc.code,
                    str(exc),
                    task_id=task_id,
                    stage=exc.stage,
                    retryable=exc.retryable,
                    source_ids=exc.source_ids,
                    details=exc.details,
                ) from exc
            attempt = int(task["attempts"].get("revision_authorization", 0)) + 1
            existing_authorization = artifacts.get("revision_authorization")
            if isinstance(existing_authorization, Mapping) and str(artifacts["revision_plan"]["artifact_id"]) in {
                str(value) for value in existing_authorization.get("source_artifacts", [])
            }:
                raise RuntimeOrchestratorError(RuntimeErrorCode.RETRY_BLOCKED, "current revision plan is already authorized", task_id=task_id, stage="revision_authorization")
            task["attempts"]["revision_authorization"] = attempt
            value = self.store.commit({"runtime_task": task})
            task = _task(value)
            attempt_root = _safe_child(root / "attempts" / "revision_authorization" / f"attempt-{attempt:02d}", root)
            attempt_root.mkdir(parents=True, exist_ok=False)
            started = _utc_now()
            outcome = StageOutcome(
                {"revision_authorization": authorization},
                validation,
                parsed_response=authorization,
                canonicalized_response=authorization,
                executor={"backend": "deterministic", "calls": []},
            )
            record = self.store.write_artifact(
                {"runtime_task": task},
                stage="revision_authorization",
                attempt=attempt,
                artifact_type="revision_authorization",
                content=ArtifactPayload(authorization).bytes(),
                suffix=".yaml",
                validator="validate_revision_authorization",
                validator_result=validation,
                source_artifacts=[str(active_record["artifact_id"]), *[str(artifacts[name]["artifact_id"]) for name in required]],
            )
            task["artifacts"].append(record)
            checkpoint = self.store.checkpoint(
                {"runtime_task": task},
                RuntimeState.REVISION_AUTHORIZED,
                _active_validated_artifact_ids(task),
            )
            task["checkpoints"].append(checkpoint)
            value = transition_task({"runtime_task": task}, RuntimeState.REVISION_AUTHORIZED, stage="revision_authorization", validator_result=validation)
            task = _task(value)
            task["stop"] = {"reason": None, "stage": None, "code": None}
            task["lifecycle"]["completed_at"] = None
            value = self.store.commit({"runtime_task": task})
            self._write_attempt_completion(attempt_root, "revision_authorization", attempt, started, outcome, result="passed")
            return self._advance(value)

    def submit_author_edit(
        self,
        task_id: str,
        *,
        command_id: str,
        expected_snapshot_token: str,
        base_artifact_id: str,
        base_draft_sha256: str,
        edited_content: str,
        story_id: str | None = None,
        timeline_id: str | None = None,
    ) -> dict[str, Any]:
        if not command_id or not isinstance(command_id, str):
            raise RuntimeOrchestratorError(RuntimeErrorCode.COMMAND_ID_REUSE_CONFLICT, "command_id is required", task_id=task_id, stage="author_edit_submission")
        try:
            normalized = normalize_draft_content(edited_content)
        except (TypeError, ValueError) as exc:
            raise RuntimeOrchestratorError(RuntimeErrorCode.STAGE_FAILED, str(exc), task_id=task_id, stage="author_edit_submission") from exc
        request_material = {
            "command_id": command_id,
            "task_id": task_id,
            "story_id": story_id,
            "timeline_id": timeline_id,
            "expected_snapshot_token": expected_snapshot_token,
            "base_artifact_id": base_artifact_id,
            "base_draft_sha256": base_draft_sha256,
            "edited_content": normalized,
        }
        request_sha256 = sha256_value(request_material)
        value = self.store.load(task_id, story_id=story_id, recover=False)
        task = _task(value)
        root = self.store.task_root(str(task["identity"]["story_id"]), task_id)
        with RuntimeTaskLock(root, stale_after_seconds=self.stale_lock_seconds):
            value = self.store.load(task_id, story_id=str(task["identity"]["story_id"]), recover=True)
            task = _task(value)
            receipts = task.setdefault("command_receipts", {})
            existing = receipts.get(command_id)
            if isinstance(existing, Mapping):
                if existing.get("request_sha256") != request_sha256:
                    raise RuntimeOrchestratorError(RuntimeErrorCode.COMMAND_ID_REUSE_CONFLICT, "command_id was already used for a different request", task_id=task_id, stage="author_edit_submission")
                if existing.get("status") == "completed":
                    if task.get("pending_stage") and RuntimeState(str(task["lifecycle"]["status"])) in {
                        RuntimeState.STOP_BEFORE_REVISION, RuntimeState.AWAITING_USER_APPROVAL,
                    }:
                        advanced = self._advance({"runtime_task": task})
                        return {"author_edit_submission": copy.deepcopy(existing.get("result")), **advanced, "idempotent_replay": True}
                    return {
                        "author_edit_submission": copy.deepcopy(existing.get("result")),
                        "runtime_snapshot": runtime_snapshot({"runtime_task": task})["runtime_snapshot"],
                        "idempotent_replay": True,
                    }
            state = RuntimeState(str(task["lifecycle"]["status"]))
            if state not in {RuntimeState.STOP_BEFORE_REVISION, RuntimeState.AWAITING_USER_APPROVAL}:
                raise RuntimeOrchestratorError(RuntimeErrorCode.INVALID_STATE_TRANSITION, "submit_author_edit is not available in the current Runtime state", task_id=task_id, stage="author_edit_submission", details={"state": state.value})
            identity = task["identity"]
            if (story_id is not None and identity.get("story_id") != story_id) or (timeline_id is not None and identity.get("timeline_id") != timeline_id):
                raise RuntimeOrchestratorError(RuntimeErrorCode.AUTHOR_EDIT_BASE_STALE, "author edit scope does not match Runtime task", task_id=task_id, stage="author_edit_submission")
            actual_snapshot = runtime_snapshot({"runtime_task": task})["runtime_snapshot"]["snapshot_token"]
            active = self.store.resolve_active_draft({"runtime_task": task})
            reference = active["reference"]
            record = active["record"]
            if (
                expected_snapshot_token != actual_snapshot
                or reference.get("artifact_id") != base_artifact_id
                or reference.get("sha256") != base_draft_sha256
            ):
                raise RuntimeOrchestratorError(
                    RuntimeErrorCode.AUTHOR_EDIT_BASE_STALE,
                    "author edit base or Runtime snapshot is stale",
                    task_id=task_id,
                    stage="author_edit_submission",
                    source_ids=[base_artifact_id],
                    details={"active_artifact_id": reference.get("artifact_id"), "active_sha256": reference.get("sha256")},
                )
            base_content = str(active["content"])
            if normalize_draft_content(base_content) == normalized:
                raise RuntimeOrchestratorError(RuntimeErrorCode.AUTHOR_EDIT_NO_CHANGES, "author edit does not change the active draft", task_id=task_id, stage="author_edit_submission")

            attempt = int(task["attempts"].get("author_edit_submission", 0)) + 1
            evidence_created_at = str(task["lifecycle"].get("updated_at") or task["lifecycle"].get("created_at"))
            author_edit_id = f"author-edit-{attempt:02d}-{sha256_value({'command_id': command_id, 'request_sha256': request_sha256})[:16]}"
            validation = {"status": "passed", "server_sha256": _sha256_bytes(normalized.encode("utf-8")), "production_write_performed": False, "index_write_performed": False}
            author_record = self.store.write_artifact(
                {"runtime_task": task}, stage="author_edit_submission", attempt=attempt,
                artifact_type="author_edited_draft", content=normalized.encode("utf-8"), suffix=".md",
                validator="validate_author_edit_submission", validator_result=validation,
                source_artifacts=[str(record["artifact_id"])], reuse_existing=True,
                record_metadata={"producer": "author", "base_artifact_id": str(record["artifact_id"]), "base_draft_sha256": str(record["sha256"]), "author_edit_id": author_edit_id, "command_id": command_id},
            )
            diff = build_author_edit_diff(
                task_id=task_id, author_edit_id=author_edit_id, base_artifact=record,
                edited_artifact=author_record, base_content=base_content, edited_content=normalized,
                created_at=evidence_created_at,
            )
            diff_record = self.store.write_artifact(
                {"runtime_task": task}, stage="author_edit_submission", attempt=attempt,
                artifact_type="author-edit-diff", content=ArtifactPayload(diff).bytes(), suffix=".yaml",
                validator="validate_author_edit_diff", validator_result=validation,
                source_artifacts=[str(record["artifact_id"]), str(author_record["artifact_id"])], reuse_existing=True,
            )
            invalidated_ids = _downstream_artifact_ids(task, str(record["artifact_id"]))
            invalidation = build_artifact_invalidation(
                task_id=task_id, caused_by=author_record, invalidated_artifact_ids=invalidated_ids,
                created_at=evidence_created_at,
            )
            invalidation_record = self.store.write_artifact(
                {"runtime_task": task}, stage="author_edit_submission", attempt=attempt,
                artifact_type="artifact_invalidation", content=ArtifactPayload(invalidation).bytes(), suffix=".yaml",
                validator="validate_artifact_invalidation", validator_result=validation,
                source_artifacts=[str(author_record["artifact_id"]), *invalidated_ids], reuse_existing=True,
            )
            task["attempts"]["author_edit_submission"] = attempt
            task["artifacts"].extend([author_record, diff_record, invalidation_record])
            task["artifact_invalidations"].append({
                "evidence_artifact_id": str(invalidation_record["artifact_id"]),
                "caused_by_artifact_id": str(author_record["artifact_id"]),
                "invalidated_artifact_ids": invalidated_ids,
            })
            task["active_draft"] = draft_reference(author_record, producer="author", base_artifact_id=str(record["artifact_id"]))
            task["pending_stage"] = "audit"
            result = {
                "command_id": command_id, "author_edit_id": author_edit_id,
                "artifact_id": str(author_record["artifact_id"]), "artifact_type": "author_edited_draft",
                "edited_draft_sha256": str(author_record["sha256"]),
                "base_artifact_id": str(record["artifact_id"]), "base_draft_sha256": str(record["sha256"]),
                "diff_artifact_id": str(diff_record["artifact_id"]),
                "invalidation_artifact_id": str(invalidation_record["artifact_id"]),
                "invalidated_artifact_ids": invalidated_ids,
            }
            receipts[command_id] = {"status": "completed", "request_sha256": request_sha256, "result": copy.deepcopy(result)}
            checkpoint = self.store.checkpoint({"runtime_task": task}, state, _active_validated_artifact_ids(task))
            task["checkpoints"].append(checkpoint)
            task["stop"] = {"reason": None, "stage": None, "code": None}
            task["lifecycle"]["completed_at"] = None
            value = self.store.commit({"runtime_task": task})
            advanced = self._advance(value)
            return {"author_edit_submission": result, **advanced}

    def retry(self, task_id: str, *, stage: str, story_id: str | None = None) -> dict[str, Any]:
        definition = STAGE_REGISTRY.get(stage)
        if definition is None or definition.retry_policy == "never":
            raise RuntimeOrchestratorError(RuntimeErrorCode.RETRY_BLOCKED, "stage is not retryable", task_id=task_id, stage=stage)
        if definition.retry_policy not in {"failed_stage_only", "deterministic_rebuild", "explicit_retry"}:
            raise RuntimeOrchestratorError(RuntimeErrorCode.RETRY_BLOCKED, "unsupported retry policy", task_id=task_id, stage=stage)
        value = self.store.load(task_id, story_id=story_id, recover=False)
        task = _task(value)
        if RuntimeState(task["lifecycle"]["status"]) != RuntimeState.FAILED:
            raise RuntimeOrchestratorError(RuntimeErrorCode.RETRY_BLOCKED, "only FAILED task can retry", task_id=task_id, stage=stage)
        if task["lifecycle"].get("current_stage") != stage:
            raise RuntimeOrchestratorError(RuntimeErrorCode.RETRY_BLOCKED, "retry stage does not match current failed stage", task_id=task_id, stage=stage, details={"current_stage": task["lifecycle"].get("current_stage")})
        error = task.get("last_error") or {}
        error_body = error.get("runtime_error", {}) if isinstance(error, Mapping) else {}
        if error_body.get("stage") != stage:
            raise RuntimeOrchestratorError(RuntimeErrorCode.RETRY_BLOCKED, "retry stage does not match failed stage", task_id=task_id, stage=stage, details={"failed_stage": error_body.get("stage")})
        if definition.max_attempts is not None and int(task["attempts"].get(stage, 0)) >= definition.max_attempts:
            raise RuntimeOrchestratorError(RuntimeErrorCode.RETRY_BLOCKED, "stage retry attempt limit reached", task_id=task_id, stage=stage, details={"max_attempts": definition.max_attempts})
        root = self.store.task_root(str(task["identity"]["story_id"]), task_id)
        with RuntimeTaskLock(root, stale_after_seconds=self.stale_lock_seconds):
            value = self.store.load(task_id, story_id=str(task["identity"]["story_id"]), recover=True)
            locked_task = _task(value)
            locked_error = locked_task.get("last_error") or {}
            locked_error_body = locked_error.get("runtime_error", {}) if isinstance(locked_error, Mapping) else {}
            if RuntimeState(locked_task["lifecycle"]["status"]) != RuntimeState.FAILED:
                raise RuntimeOrchestratorError(RuntimeErrorCode.RETRY_BLOCKED, "only FAILED task can retry", task_id=task_id, stage=stage)
            if locked_task["lifecycle"].get("current_stage") != stage or locked_error_body.get("stage") != stage:
                raise RuntimeOrchestratorError(RuntimeErrorCode.RETRY_BLOCKED, "retry target changed while acquiring task lock", task_id=task_id, stage=stage)
            if definition.max_attempts is not None and int(locked_task["attempts"].get(stage, 0)) >= definition.max_attempts:
                raise RuntimeOrchestratorError(RuntimeErrorCode.RETRY_BLOCKED, "stage retry attempt limit reached", task_id=task_id, stage=stage, details={"max_attempts": definition.max_attempts})
            try:
                checkpoint = self._validate_latest_checkpoint(value)
            except RuntimeOrchestratorError as exc:
                if exc.code in {
                    RuntimeErrorCode.CHECKPOINT_INVALID.value,
                    RuntimeErrorCode.ARTIFACT_HASH_MISMATCH.value,
                    RuntimeErrorCode.ARTIFACT_MISSING.value,
                }:
                    raise RuntimeOrchestratorError(
                        RuntimeErrorCode.RETRY_DEPENDENCY_CHANGED,
                        "upstream checkpoint changed; retry is forbidden",
                        task_id=task_id,
                        stage=stage,
                        details={"cause": exc.as_dict()},
                    ) from exc
                raise
            expected_predecessor = self._predecessor_state(stage)
            if stage == "audit" and checkpoint is not None and checkpoint.get("state") in {
                RuntimeState.STOP_BEFORE_REVISION.value,
                RuntimeState.AWAITING_USER_APPROVAL.value,
            }:
                expected_predecessor = RuntimeState(str(checkpoint["state"]))
            if checkpoint is None:
                if expected_predecessor != RuntimeState.PLANNING:
                    raise RuntimeOrchestratorError(RuntimeErrorCode.RETRY_DEPENDENCY_CHANGED, "retry has no required upstream checkpoint", task_id=task_id, stage=stage)
            elif checkpoint.get("state") != expected_predecessor.value:
                raise RuntimeOrchestratorError(RuntimeErrorCode.RETRY_DEPENDENCY_CHANGED, "retry checkpoint no longer matches stage predecessor", task_id=task_id, stage=stage, details={"expected": expected_predecessor.value, "actual": checkpoint.get("state")})
            if definition.retry_policy == "deterministic_rebuild":
                self._validate_deterministic_rebuild(value, definition, checkpoint, task_id=task_id, story_id=story_id)
            task = _task(value)
            task["lifecycle"]["status"] = expected_predecessor.value
            task["lifecycle"]["current_stage"] = self._state_stage(expected_predecessor)
            task["lifecycle"]["previous_stage"] = "failed"
            task["lifecycle"]["completed_at"] = None
            task["last_error"] = None
            task["stop"] = {"reason": None, "stage": None, "code": None}
            value = self.store.commit({"runtime_task": task})
            return self._advance(value)

    def _validate_deterministic_rebuild(
        self,
        task_value: Mapping[str, Any],
        definition: StageDefinition,
        checkpoint: Mapping[str, Any] | None,
        *,
        task_id: str,
        story_id: str | None,
    ) -> None:
        task = _task(task_value)
        identity = task.get("identity", {})
        request = task.get("request", {})
        safety = task.get("safety", {})
        request_task_id = request.get("task_id") or request.get("request_id")
        identity_matches = (
            isinstance(identity, Mapping)
            and isinstance(request, Mapping)
            and identity.get("task_id") == task.get("task_id") == task_id
            and identity.get("story_id") == request.get("story_id")
            and identity.get("timeline_id") == request.get("timeline_id")
            and request_task_id == task_id
            and (story_id is None or identity.get("story_id") == story_id)
        )
        if not identity_matches:
            raise RuntimeOrchestratorError(
                RuntimeErrorCode.RETRY_BLOCKED,
                "deterministic rebuild identity mismatch",
                task_id=task_id,
                stage=definition.stage_id,
            )
        if (
            definition.executor != "deterministic"
            or definition.production_write_allowed
            or definition.index_allowed
            or not isinstance(safety, Mapping)
            or safety.get("production_write_allowed") is not False
            or safety.get("runtime_index_allowed") is not False
        ):
            raise RuntimeOrchestratorError(
                RuntimeErrorCode.RETRY_BLOCKED,
                "deterministic rebuild safety boundary is not closed",
                task_id=task_id,
                stage=definition.stage_id,
            )
        if checkpoint is None:
            raise RuntimeOrchestratorError(
                RuntimeErrorCode.RETRY_DEPENDENCY_CHANGED,
                "deterministic rebuild requires a validated predecessor checkpoint",
                task_id=task_id,
                stage=definition.stage_id,
            )
        checkpoint_ids = {
            str(reference.get("artifact_id"))
            for reference in checkpoint.get("artifacts", [])
            if isinstance(reference, Mapping)
        }
        artifacts = _artifact_map(task)
        required = (
            (*definition.input_artifacts, "audit_report_validation")
            if definition.stage_id == "revision_plan"
            else definition.input_artifacts
        )
        for artifact_type in required:
            artifact = artifacts.get(artifact_type)
            invalid = (
                not isinstance(artifact, Mapping)
                or artifact.get("status") != "validated"
                or not _validator_passed(artifact.get("validator_result", {}))
                or str(artifact.get("artifact_id")) not in checkpoint_ids
            )
            if definition.stage_id == "revision_plan" and isinstance(artifact, Mapping):
                invalid = invalid or artifact.get("stage") != "audit" or artifact.get("validator") != "validate_audit_report"
            if invalid:
                raise RuntimeOrchestratorError(
                    RuntimeErrorCode.RETRY_DEPENDENCY_CHANGED,
                    "validated stage dependency changed; deterministic rebuild is forbidden",
                    task_id=task_id,
                    stage=definition.stage_id,
                    source_ids=[str(artifact.get("artifact_id") or "")] if isinstance(artifact, Mapping) else (),
                    details={"artifact_type": artifact_type},
                )

    def cancel(self, task_id: str, *, story_id: str | None = None) -> dict[str, Any]:
        value = self.store.load(task_id, story_id=story_id, recover=False)
        task = _task(value)
        state = RuntimeState(task["lifecycle"]["status"])
        if state == RuntimeState.CANCELLED:
            return {"runtime_task": task, "already_cancelled": True}
        if state in {RuntimeState.STOP_BEFORE_REVISION, RuntimeState.FAILED}:
            raise RuntimeOrchestratorError(RuntimeErrorCode.INVALID_STATE_TRANSITION, f"cannot cancel {state.value}", task_id=task_id)
        root = self.store.task_root(str(task["identity"]["story_id"]), task_id)
        lock = RuntimeTaskLock(root, stale_after_seconds=self.stale_lock_seconds)
        try:
            lock.acquire()
        except RuntimeOrchestratorError as exc:
            if exc.code != RuntimeErrorCode.TASK_LOCKED.value:
                raise
            path = self.store.request_cancel(value)
            return {"runtime_cancel": {"task_id": task_id, "status": "cancellation_requested", "request_path": str(path), "artifacts_deleted": False}}
        try:
            value = transition_task(value, RuntimeState.CANCELLED, stage=str(task["lifecycle"].get("current_stage") or "runtime"))
            return self.store.commit(value)
        finally:
            lock.release()

    def inspect(self, task_id: str, *, story_id: str | None = None) -> dict[str, Any]:
        value = self.store.load(task_id, story_id=story_id, recover=False)
        task = _task(value)
        checkpoint = self._latest_checkpoint(task)
        return {
            "runtime_inspection": {
                "task_id": task["task_id"],
                "run_id": task["run_id"],
                "identity": copy.deepcopy(task["identity"]),
                "status": task["lifecycle"]["status"],
                "current_stage": task["lifecycle"].get("current_stage"),
                "last_validated_checkpoint": copy.deepcopy(checkpoint),
                "attempt_counts": copy.deepcopy(task["attempts"]),
                "artifacts": [
                    {key: row.get(key) for key in ("artifact_id", "artifact_type", "stage", "path", "sha256", "status", "attempt")}
                    for row in task.get("artifacts", []) if isinstance(row, Mapping)
                ],
                "active_draft": copy.deepcopy(task.get("active_draft")),
                "artifact_invalidations": copy.deepcopy(task.get("artifact_invalidations", [])),
                "last_error": copy.deepcopy(task.get("last_error")),
                "stop": copy.deepcopy(task.get("stop")),
                "production_write_allowed": bool(task.get("safety", {}).get("production_write_allowed", False)),
                "runtime_index_allowed": bool(task.get("safety", {}).get("runtime_index_allowed", False)),
                "writeback_authorization": copy.deepcopy(task.get("safety", {})) if task.get("safety", {}).get("production_write_allowed") else None,
            }
        }

    def snapshot(self, task_id: str, *, story_id: str | None = None) -> dict[str, Any]:
        return runtime_snapshot(self.store.load(task_id, story_id=story_id, recover=False))

    def active_task(
        self,
        *,
        story_id: str,
        timeline_id: str,
        volume: int | None,
        chapter: int | None,
        scene: int | None = None,
    ) -> dict[str, Any]:
        return self.store.resolve_active_task(
            story_id=story_id,
            timeline_id=timeline_id,
            volume=volume,
            chapter=chapter,
            scene=scene,
        )

    def list(self, *, story_id: str | None = None, status: str | None = None) -> dict[str, Any]:
        return {"runtime_tasks": self.store.list_tasks(story_id=story_id, status=status)}

    def cleanup(self, *, story_id: str | None = None, older_than_seconds: int | None = None, dry_run: bool = True) -> dict[str, Any]:
        now = time.time()
        candidates: list[dict[str, Any]] = []
        changed: list[str] = []
        for row in self.store.list_tasks(story_id=story_id):
            if row["status"] not in {RuntimeState.FAILED.value, RuntimeState.CANCELLED.value}:
                continue
            root = self.store.find(str(row["task_id"]), story_id=str(row["story"]))
            age = now - (root / "task.yaml").stat().st_mtime
            if older_than_seconds is not None and age < older_than_seconds:
                continue
            temp_files = [path for path in root.rglob("*.tmp")]
            candidates.append({"task_id": row["task_id"], "story": row["story"], "status": row["status"], "age_seconds": int(age), "temporary_files": [str(path) for path in temp_files], "protected_task_retained": True})
            if not dry_run:
                for path in temp_files:
                    path.unlink(missing_ok=True)
                    changed.append(str(path))
        return {"runtime_cleanup": {"dry_run": dry_run, "candidates": candidates, "removed_temporary_files": changed, "validated_checkpoints_deleted": 0, "raw_responses_deleted": 0, "final_results_deleted": 0}}

    def _advance(self, task_value: Mapping[str, Any]) -> dict[str, Any]:
        value = task_value
        while True:
            task = _task(value)
            state = RuntimeState(task["lifecycle"]["status"])
            pending_stage = str(task.get("pending_stage") or "")
            if state == RuntimeState.STOP_BEFORE_REVISION and not pending_stage:
                return {"runtime_result": {"task": task, "already_at_terminal_boundary": False}}
            if state == RuntimeState.AWAITING_USER_APPROVAL and not pending_stage:
                return {"runtime_result": {"task": task, "already_awaiting_user_approval": False}}
            if state == RuntimeState.CANCELLED:
                return {"runtime_result": {"task": task, "cancelled": True}}
            if self.store.cancel_requested(value):
                value = transition_task(value, RuntimeState.CANCELLED, stage=str(task["lifecycle"].get("current_stage") or "runtime"))
                value = self.store.commit(value)
                continue
            stage = pending_stage or self._next_stage(task)
            if stage is None:
                raise RuntimeOrchestratorError(RuntimeErrorCode.RESUME_BLOCKED, f"no deterministic next stage from {state.value}", task_id=str(task["task_id"]))
            value = self._execute_stage(value, stage)

    def _execute_stage(self, task_value: Mapping[str, Any], stage_id: str) -> dict[str, Any]:
        definition = STAGE_REGISTRY[stage_id]
        value = task_value
        task = _task(value)
        current = RuntimeState(task["lifecycle"]["status"])
        if current != definition.running_state:
            value = transition_task(value, definition.running_state, stage=stage_id)
            value = self.store.commit(value)
            task = _task(value)
        attempt = int(task["attempts"].get(stage_id, 0)) + 1
        task["attempts"][stage_id] = attempt
        value = self.store.commit({"runtime_task": task})
        task = _task(value)
        root = self.store.task_root(str(task["identity"]["story_id"]), str(task["task_id"]))
        attempt_root = _safe_child(root / "attempts" / stage_id / f"attempt-{attempt:02d}", root)
        attempt_root.mkdir(parents=True, exist_ok=False)
        started = _utc_now()
        _atomic_yaml(attempt_root / "attempt.yaml", {"attempt": {"attempt_id": f"{stage_id}-{attempt:02d}", "stage": stage_id, "executor": copy.deepcopy(task.get("executor", {})), "started_at": started, "finished_at": None, "result": "running", "raw_response": None, "parsed_response": None, "canonicalized_response": None, "validation": None, "error": None}})
        artifacts = _artifact_map(task)
        try:
            self._verify_stage_dependencies(value, definition, artifacts)
            outcome = self.driver.execute(stage_id, copy.deepcopy(task), artifacts, attempt_root)
            if not isinstance(outcome, StageOutcome):
                raise RuntimeOrchestratorError(RuntimeErrorCode.STAGE_FAILED, "runtime driver returned invalid StageOutcome", task_id=str(task["task_id"]), stage=stage_id, attempt=attempt)
            if not _validator_passed(outcome.validation):
                raise RuntimeOrchestratorError(RuntimeErrorCode.STAGE_FAILED, "formal stage validator did not pass", task_id=str(task["task_id"]), stage=stage_id, attempt=attempt, retryable=definition.retry_policy != "never", details={"validation": copy.deepcopy(dict(outcome.validation))})
            for counter, increment in outcome.subattempts.items():
                if counter not in task["attempts"] or not isinstance(increment, int) or increment < 0:
                    raise RuntimeOrchestratorError(RuntimeErrorCode.STAGE_FAILED, "driver returned invalid subattempt counter", task_id=str(task["task_id"]), stage=stage_id, attempt=attempt, details={"counter": counter, "increment": increment})
                task["attempts"][counter] += increment
            if stage_id in {"generator_skeleton", "generator_rendering"}:
                coverage_state = RuntimeState.SKELETON_COVERAGE_VALIDATING if stage_id == "generator_skeleton" else RuntimeState.RENDERING_COVERAGE_VALIDATING
                value = transition_task({"runtime_task": task}, coverage_state, stage=f"{stage_id}_coverage")
                value = self.store.commit(value)
                task = _task(value)
            source_ids = [str(row["artifact_id"]) for row in artifacts.values()]
            records: list[dict[str, Any]] = []
            for artifact_type, raw_payload in outcome.artifacts.items():
                payload = raw_payload if isinstance(raw_payload, ArtifactPayload) else ArtifactPayload(raw_payload)
                record = self.store.write_artifact(
                    {"runtime_task": task}, stage=stage_id, attempt=attempt, artifact_type=artifact_type,
                    content=payload.bytes(), suffix=payload.suffix,
                    validator=definition.validator, validator_result=outcome.validation,
                    source_artifacts=source_ids,
                )
                records.append(record)
            missing = set(definition.output_artifacts) - {row["artifact_type"] for row in records}
            if missing:
                raise RuntimeOrchestratorError(RuntimeErrorCode.ARTIFACT_MISSING, "stage output artifact missing", task_id=str(task["task_id"]), stage=stage_id, attempt=attempt, details={"missing": sorted(missing)})
            task["artifacts"].extend(records)
            draft_records = {str(row.get("artifact_type")): row for row in records}
            if stage_id == "generator_rendering" and "rendered_draft" in draft_records:
                task["active_draft"] = draft_reference(draft_records["rendered_draft"], producer="generator")
            elif stage_id == "revision_execution" and "revised_draft" in draft_records:
                previous = task.get("active_draft") or {}
                task["active_draft"] = draft_reference(
                    draft_records["revised_draft"], producer="reviser",
                    base_artifact_id=str(previous.get("artifact_id") or "") or None,
                )
            if task.get("pending_stage") == stage_id:
                task["pending_stage"] = None
            checkpoint = self.store.checkpoint({"runtime_task": task}, definition.validated_state, _active_validated_artifact_ids(task))
            task["checkpoints"].append(checkpoint)
            value = transition_task({"runtime_task": task}, definition.validated_state, stage=stage_id, validator_result=outcome.validation)
            value = self.store.commit(value)
            self._write_attempt_completion(attempt_root, stage_id, attempt, started, outcome, result="passed")
            if stage_id == "revision_plan":
                value = transition_task(value, RuntimeState.STOP_BEFORE_REVISION, stage="stop_before_revision")
                value = self.store.commit(value)
            return value
        except Exception as exc:
            error = exc if isinstance(exc, RuntimeOrchestratorError) else RuntimeOrchestratorError(RuntimeErrorCode.STAGE_FAILED, str(exc), task_id=str(task["task_id"]), stage=stage_id, attempt=attempt, retryable=definition.retry_policy != "never", details={"exception_type": type(exc).__name__})
            error.stage = error.stage or stage_id
            error.task_id = error.task_id or str(task["task_id"])
            error.attempt = error.attempt or attempt
            self._write_attempt_failure(attempt_root, stage_id, attempt, started, error)
            current_value = self.store.load(str(task["task_id"]), story_id=str(task["identity"]["story_id"]), recover=False)
            failed_task = _task(current_value)
            try:
                failed_value = transition_task(current_value, RuntimeState.FAILED, stage=stage_id)
            except RuntimeOrchestratorError:
                failed_value = current_value
            failed_task = _task(failed_value)
            failed_task["last_error"] = error.as_dict()
            failed_task["stop"] = {"reason": "stage_failed", "stage": stage_id, "code": error.code}
            error_path = root / "errors" / f"{stage_id}-attempt-{attempt:02d}.yaml"
            _atomic_yaml(error_path, error.as_dict())
            self.store.commit({"runtime_task": failed_task})
            raise error from exc if error is not exc else None

    def _write_attempt_completion(self, root: Path, stage: str, attempt: int, started: str, outcome: StageOutcome, *, result: str) -> None:
        fields = {
            "raw_response": outcome.raw_response,
            "parsed_response": outcome.parsed_response,
            "canonicalized_response": outcome.canonicalized_response,
        }
        paths: dict[str, str | None] = {}
        for key, value in fields.items():
            if value is None:
                paths[key] = None
                continue
            path = root / f"{key}.json"
            _atomic_write(path, _attempt_payload(value))
            paths[key] = path.name
        _atomic_yaml(root / "attempt.yaml", {"attempt": {"attempt_id": f"{stage}-{attempt:02d}", "stage": stage, "executor": copy.deepcopy(dict(outcome.executor)), "started_at": started, "finished_at": _utc_now(), "result": result, **paths, "validation": copy.deepcopy(dict(outcome.validation)), "error": None}})

    def _write_attempt_failure(self, root: Path, stage: str, attempt: int, started: str, error: RuntimeOrchestratorError) -> None:
        _atomic_yaml(root / "attempt.yaml", {"attempt": {"attempt_id": f"{stage}-{attempt:02d}", "stage": stage, "executor": {}, "started_at": started, "finished_at": _utc_now(), "result": "failed", "raw_response": None, "parsed_response": None, "canonicalized_response": None, "validation": None, "error": error.as_dict()["runtime_error"]}})

    def _verify_stage_dependencies(self, task_value: Mapping[str, Any], definition: StageDefinition, artifacts: Mapping[str, Mapping[str, Any]]) -> None:
        # Ruler creates its planning inputs through the existing Planning interface.
        required = () if definition.stage_id == "ruler" else definition.input_artifacts
        missing = [name for name in required if name not in artifacts]
        if missing:
            raise RuntimeOrchestratorError(RuntimeErrorCode.ARTIFACT_MISSING, "required stage artifacts are missing", task_id=str(_task(task_value)["task_id"]), stage=definition.stage_id, details={"missing": missing})
        for name in required:
            self.store.verify_artifact(task_value, artifacts[name])

    def _latest_checkpoint(self, task: Mapping[str, Any]) -> Mapping[str, Any] | None:
        rows = [row for row in task.get("checkpoints", []) if isinstance(row, Mapping)]
        if not rows:
            return None
        return rows[-1]

    def _validate_latest_checkpoint(self, task_value: Mapping[str, Any]) -> Mapping[str, Any] | None:
        task = _task(task_value)
        checkpoint = self._latest_checkpoint(task)
        if checkpoint is not None:
            # Preserve artifact integrity errors for resume callers. Retry has a
            # separate boundary that deliberately translates these into
            # RUNTIME_RETRY_DEPENDENCY_CHANGED.
            self.store.validate_checkpoint(task_value, checkpoint)
        return checkpoint

    def _rollback_uncommitted_running_state(self, task_value: Mapping[str, Any]) -> dict[str, Any]:
        task = _task(task_value)
        state = RuntimeState(task["lifecycle"]["status"])
        if state not in RUNNING_STATES:
            return task_value
        checkpoint = self._latest_checkpoint(task)
        target = RuntimeState(str(checkpoint["state"])) if checkpoint is not None else RuntimeState.PLANNING
        task["lifecycle"]["status"] = target.value
        task["lifecycle"]["current_stage"] = self._state_stage(target)
        task["lifecycle"]["previous_stage"] = "crash_recovery"
        task["stop"] = {"reason": None, "stage": None, "code": None}
        return self.store.commit({"runtime_task": task})

    @staticmethod
    def _next_stage(task: Mapping[str, Any]) -> str | None:
        state = RuntimeState(str(task["lifecycle"]["status"]))
        if state == RuntimeState.AUDIT_REPORT_VALIDATED:
            validation = _artifact_map(task).get("audit_report_validation", {}).get("validator_result", {})
            return "audit_approval_gate" if isinstance(validation, Mapping) and validation.get("release_allowed") is True else "revision_plan"
        return {
            RuntimeState.PLANNING: "ruler",
            RuntimeState.RULER_VALIDATED: "judgment",
            RuntimeState.PLAN_VALIDATED: "generator_skeleton",
            RuntimeState.SKELETON_VALIDATED: "generator_rendering",
            RuntimeState.RENDERING_VALIDATED: "audit",
            RuntimeState.REVISION_AUTHORIZED: "revision_preparation",
            RuntimeState.REVISING: "revision_execution",
            RuntimeState.REVISED_DRAFT_VALIDATED: "reaudit",
            RuntimeState.REAUDIT_REPORT_VALIDATED: "approval_gate",
        }.get(state)

    @staticmethod
    def _predecessor_state(stage: str) -> RuntimeState:
        return {
            "ruler": RuntimeState.PLANNING,
            "judgment": RuntimeState.RULER_VALIDATED,
            "generator_skeleton": RuntimeState.PLAN_VALIDATED,
            "generator_rendering": RuntimeState.SKELETON_VALIDATED,
            "audit": RuntimeState.RENDERING_VALIDATED,
            "revision_plan": RuntimeState.AUDIT_REPORT_VALIDATED,
            "revision_preparation": RuntimeState.REVISION_AUTHORIZED,
            "revision_execution": RuntimeState.REVISING,
            "reaudit": RuntimeState.REVISED_DRAFT_VALIDATED,
            "approval_gate": RuntimeState.REAUDIT_REPORT_VALIDATED,
            "audit_approval_gate": RuntimeState.AUDIT_REPORT_VALIDATED,
        }[stage]

    @staticmethod
    def _state_stage(state: RuntimeState) -> str | None:
        return {
            RuntimeState.PLANNING: "planning",
            RuntimeState.RULER_VALIDATED: "ruler",
            RuntimeState.PLAN_VALIDATED: "judgment",
            RuntimeState.SKELETON_VALIDATED: "generator_skeleton",
            RuntimeState.RENDERING_VALIDATED: "generator_rendering",
            RuntimeState.AUDIT_REPORT_VALIDATED: "audit",
            RuntimeState.REVISION_PLAN_VALIDATED: "revision_plan",
            RuntimeState.REVISION_AUTHORIZED: "revision_authorization",
            RuntimeState.REVISING: "revision_preparation",
            RuntimeState.REVISED_DRAFT_VALIDATED: "revision_execution",
            RuntimeState.REAUDIT_REPORT_VALIDATED: "reaudit",
            RuntimeState.AWAITING_USER_APPROVAL: "approval_gate",
        }.get(state)
