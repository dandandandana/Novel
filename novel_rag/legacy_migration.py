from __future__ import annotations

import copy
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from .layout import story_index_path
from .writeback import (
    _atomic_write,
    _canonical_target,
    build_approval,
    build_writeback_preview,
    canonical_content_sha256,
    canonicalize_prose,
    commit_staged_transaction,
    dump_yaml,
    prepare_writeback,
    production_manifest,
    rollback_transaction,
    sha256_bytes,
    sha256_value,
    stage_transaction,
    utc_now,
    validate_approval,
    validate_state_delta_proposal,
    validate_writeback_plan,
    verify_committed_writeback,
    WritebackPipelineError,
)


LEGACY_RECORD_SCHEMA_VERSION = "legacy-migration-record-v1.0"
LEGACY_PREVIEW_SCHEMA_VERSION = "legacy-writeback-preview-v1.0"


def _read_mapping(path: Path) -> dict[str, Any]:
    value = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if not isinstance(value, Mapping):
        raise WritebackPipelineError(
            "LEGACY_MIGRATION_ARTIFACT_INVALID",
            f"expected a YAML mapping: {path}",
        )
    return copy.deepcopy(dict(value))


def _write_yaml(path: Path, value: Mapping[str, Any]) -> None:
    _atomic_write(path, dump_yaml(value))


def _deep_merge(base: Any, patch: Any) -> Any:
    if isinstance(base, Mapping) and isinstance(patch, Mapping):
        merged = copy.deepcopy(dict(base))
        for key, value in patch.items():
            merged[str(key)] = _deep_merge(merged.get(str(key)), value)
        return merged
    return copy.deepcopy(patch)


def _sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def _safe_repository_path(repository_root: Path, value: str) -> Path:
    path = (repository_root / Path(value)).resolve()
    try:
        path.relative_to(repository_root.resolve())
    except ValueError as exc:
        raise WritebackPipelineError(
            "LEGACY_MIGRATION_SOURCE_UNAUTHORIZED",
            "legacy draft path escapes the repository",
            details={"path": value},
        ) from exc
    return path


def build_state_delta_proposal(
    *,
    task_id: str,
    identity: Mapping[str, Any],
    approved_draft: str,
    approved_draft_sha256: str,
    library_root: Path,
    delta_specs: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    proposal: dict[str, Any] = {
        "schema_version": "state-delta-proposal-v1.0",
        "task_id": task_id,
        "story_id": identity["story_id"],
        "timeline_id": identity["timeline_id"],
        "source_draft_sha256": approved_draft_sha256,
        "extraction": {
            "executor": "approved-legacy-prose-deterministic-adapter",
            "model_calls": 0,
            "intermediate_current_state_policy": "defer-transient-current-state-to-final-contiguous-chapter",
        },
        "history_events": [],
        "character_state_changes": [],
        "world_state_changes": [],
        "outline_progress": [],
    }
    canonical = canonicalize_prose(approved_draft)
    story_root = library_root / "stories" / str(identity["story_id"])
    for raw in delta_specs:
        spec = copy.deepcopy(dict(raw))
        group = str(spec["group"])
        if group not in {
            "history_events", "character_state_changes", "world_state_changes", "outline_progress"
        }:
            raise WritebackPipelineError(
                "WRITEBACK_STATE_DELTA_INVALID", "unsupported legacy delta group", details={"group": group}
            )
        evidence = str(spec["evidence"])
        if canonical.count(evidence) != 1:
            raise WritebackPipelineError(
                "WRITEBACK_STATE_DELTA_INVALID",
                "legacy state evidence must occur exactly once in approved prose",
                details={"delta_id": spec.get("delta_id"), "occurrences": canonical.count(evidence)},
            )
        start = canonical.index(evidence)
        end = start + len(evidence)
        target = str(spec["target"])
        target_path = (story_root / target).resolve()
        try:
            target_path.relative_to(story_root.resolve())
        except ValueError as exc:
            raise WritebackPipelineError(
                "WRITEBACK_TARGET_UNAUTHORIZED", "legacy state target escapes the story", details={"target": target}
            ) from exc
        before = _read_mapping(target_path) if target_path.is_file() else None
        operation = str(spec.get("operation") or ("update" if before is not None else "add"))
        if "after" in spec:
            after = copy.deepcopy(spec["after"])
        elif before is not None and "patch" in spec:
            after = _deep_merge(before, spec["patch"])
        else:
            raise WritebackPipelineError(
                "WRITEBACK_STATE_DELTA_INVALID", "legacy state delta lacks an after image", details={"target": target}
            )
        proposal[group].append({
            "delta_id": str(spec["delta_id"]),
            "type": str(spec.get("type") or group.removesuffix("_changes")),
            "target": target,
            "before": before,
            "after": after,
            "expected_before_hash": _sha256_file(target_path) if target_path.is_file() else None,
            "operation": operation,
            "evidence_span": {"start": start, "end": end},
            "evidence_text_hash": sha256_bytes(evidence.encode("utf-8")),
            "confidence": float(spec.get("confidence", 1.0)),
            "required": bool(spec.get("required", True)),
            "requires_review": False,
        })
    return proposal


class ApprovedLegacyMigrationRunner:
    def __init__(self, repository_root: Path, library_root: Path, index_root: Path) -> None:
        self.repository_root = repository_root.resolve()
        self.library_root = library_root.resolve()
        self.index_root = index_root.resolve()

    def _artifact_root(self, migration_id: str) -> Path:
        return self.library_root / "runtime" / "legacy-migrations" / migration_id

    def _canonical_is_exact(self, entry: Mapping[str, Any]) -> bool:
        target = self.library_root / str(entry["canonical_target"])
        if not target.is_file():
            return False
        document = _read_mapping(target)
        metadata = document.get("metadata") if isinstance(document.get("metadata"), Mapping) else {}
        content = document.get("content")
        return (
            isinstance(content, str)
            and metadata.get("source_draft_sha256") == entry.get("approved_sha256")
            and metadata.get("canonical_content_sha256") == canonical_content_sha256(content)
        )

    def _indexed_exactly_once(self, entry: Mapping[str, Any]) -> bool:
        database = story_index_path(self.index_root, str(entry["story_id"]))
        if not database.is_file():
            return False
        target = (self.library_root / str(entry["canonical_target"])).resolve()
        connection = sqlite3.connect(database)
        try:
            rows = connection.execute(
                "SELECT source_file FROM documents WHERE story_id = ?",
                (str(entry["story_id"]),),
            ).fetchall()
        finally:
            connection.close()
        return sum(Path(str(row[0])).resolve() == target for row in rows) == 1

    def _already_migrated(self, entry: Mapping[str, Any]) -> dict[str, Any] | None:
        record_path = self._artifact_root(str(entry["migration_id"])) / "legacy-migration-record.yaml"
        if not record_path.is_file():
            return None
        record = _read_mapping(record_path)
        committed_targets = record.get("committed_non_index_targets")
        targets_consistent = isinstance(committed_targets, Mapping) and all(
            (self.library_root / str(target)).is_file()
            and _sha256_file(self.library_root / str(target)) == str(expected_hash)
            for target, expected_hash in committed_targets.items()
        )
        if (
            record.get("schema_version") != LEGACY_RECORD_SCHEMA_VERSION
            or record.get("source_approved_sha256") != entry.get("approved_sha256")
            or record.get("canonical_target") != entry.get("canonical_target")
            or not targets_consistent
            or not self._canonical_is_exact(entry)
            or not self._indexed_exactly_once(entry)
        ):
            raise WritebackPipelineError(
                "LEGACY_MIGRATION_RECORD_STALE",
                "migration record, canonical target, or production index is inconsistent",
                details={"migration_id": entry.get("migration_id")},
            )
        return {
            "migration_id": entry["migration_id"],
            "status": "already_migrated",
            "transaction_id": record.get("transaction_id"),
            "canonical_sha256": record.get("canonical_sha256"),
            "model_calls": 0,
            "production_mutations": 0,
            "duplicate_history": 0,
            "duplicate_state": 0,
            "duplicate_index": 0,
        }

    def execute(
        self,
        entry: Mapping[str, Any],
        *,
        delta_specs: Sequence[Mapping[str, Any]] = (),
    ) -> dict[str, Any]:
        existing = self._already_migrated(entry)
        if existing is not None:
            return existing
        if entry.get("status") != "READY" or entry.get("migration_state") != "APPROVED_PENDING_WRITEBACK":
            raise WritebackPipelineError(
                "LEGACY_MIGRATION_NOT_READY", "only READY approved legacy entries may execute"
            )
        migration_id = str(entry["migration_id"])
        task_id = "legacy-" + migration_id
        draft_path = _safe_repository_path(self.repository_root, str(entry["draft_path"]))
        if not draft_path.is_file():
            raise WritebackPipelineError("LEGACY_MIGRATION_SOURCE_MISSING", "approved legacy draft is missing")
        raw = draft_path.read_bytes()
        approved_sha256 = str(entry.get("approved_sha256") or "")
        actual_sha256 = sha256_bytes(raw)
        if not approved_sha256 or actual_sha256 != approved_sha256 or entry.get("draft_sha256") != approved_sha256:
            raise WritebackPipelineError(
                "LEGACY_APPROVAL_HASH_MISMATCH",
                "legacy draft no longer matches its exact approved SHA-256",
                details={"approved": approved_sha256, "actual": actual_sha256},
            )
        prose = raw.decode("utf-8")
        identity = {
            "story_id": str(entry["story_id"]),
            "timeline_id": str(entry["timeline_id"]),
            "volume": int(entry["volume"]),
            "chapter": int(entry["chapter"]),
        }
        expected_target = _canonical_target(identity)
        if str(entry.get("canonical_target")) != expected_target:
            raise WritebackPipelineError(
                "LEGACY_CANON_TARGET_UNRESOLVED",
                "inventory target does not match the existing writeback target policy",
                details={"inventory": entry.get("canonical_target"), "foundation": expected_target},
            )
        approval_evidence = copy.deepcopy(dict(entry.get("approval_evidence") or {}))
        revision_plan = {
            "kind": "approved-legacy-migration-adapter",
            "migration_id": migration_id,
            "source_draft_path": str(entry["draft_path"]),
            "generator_rerun": False,
            "audit_rerun": False,
            "reviser_rerun": False,
            "reaudit_rerun": False,
        }
        reaudit_report = {
            "kind": "approved-legacy-release-adapter",
            "release_decision": {"release_allowed": True},
            "approval_evidence": approval_evidence,
            "note": "No audit stage was rerun; release authority is the exact user-approved legacy artifact.",
        }
        revision_plan_sha256 = sha256_value(revision_plan)
        reaudit_report_sha256 = sha256_value(reaudit_report)
        approval = build_approval(
            task_id=task_id,
            identity=identity,
            approved_draft_sha256=approved_sha256,
            approved_revision_plan_sha256=revision_plan_sha256,
            approved_reaudit_report_sha256=reaudit_report_sha256,
            approved_action_ids=[migration_id],
            revised_draft=prose,
            approved_at=str(approval_evidence.get("approved_at") or utc_now()),
        )
        validate_approval(
            approval,
            task_id=task_id,
            identity=identity,
            revised_draft=prose,
            revised_draft_sha256=actual_sha256,
            revision_plan_sha256=revision_plan_sha256,
            reaudit_report_sha256=reaudit_report_sha256,
        )
        proposal = build_state_delta_proposal(
            task_id=task_id,
            identity=identity,
            approved_draft=prose,
            approved_draft_sha256=approved_sha256,
            library_root=self.library_root,
            delta_specs=delta_specs,
        )
        delta_validation = validate_state_delta_proposal(
            proposal,
            approved_draft=prose,
            approved_draft_sha256=approved_sha256,
            library_root=self.library_root,
            story_id=identity["story_id"],
            timeline_id=identity["timeline_id"],
        )
        if delta_validation.get("status") != "passed":
            raise WritebackPipelineError(
                str(delta_validation.get("code") or "WRITEBACK_STATE_DELTA_INVALID"),
                "legacy state delta validation failed",
                details=delta_validation,
            )
        before = production_manifest(self.library_root, self.index_root, identity["story_id"])
        plan = prepare_writeback(
            approval=approval,
            revised_draft=prose,
            revision_diff=revision_plan,
            reaudit_report=reaudit_report,
            current_production_manifest=before,
            identity=identity,
            state_delta_proposal=proposal,
            state_delta_validation=delta_validation,
            library_root=self.library_root,
            index_root=self.index_root,
            task_id=task_id,
        )
        plan_validation = validate_writeback_plan(
            plan,
            approval=approval,
            revised_draft=prose,
            revised_draft_sha256=actual_sha256,
            revision_plan_sha256=revision_plan_sha256,
            reaudit_report_sha256=reaudit_report_sha256,
            reaudit_release_allowed=True,
            state_delta_validation=delta_validation,
            current_production_manifest=before,
            library_root=self.library_root,
            index_root=self.index_root,
        )
        if plan_validation.get("status") != "passed":
            raise WritebackPipelineError(
                str(plan_validation.get("code") or "WRITEBACK_PLAN_INVALID"),
                "legacy writeback plan validation failed",
                details=plan_validation,
            )
        foundation_preview = build_writeback_preview(plan)
        canonical_operation = next(row for row in plan["operations"] if row["type"] == "canonical_prose")
        preview = {
            "schema_version": LEGACY_PREVIEW_SCHEMA_VERSION,
            "migration_id": migration_id,
            "migration_state": "WRITEBACK_VALIDATED",
            "dry_run": True,
            "target_canonical_prose": canonicalize_prose(prose),
            "canonical_target": expected_target,
            "current_target_hash": canonical_operation.get("expected_before_hash"),
            "approved_draft_hash": approved_sha256,
            "canonical_content_hash": approval["canonical_content_sha256"],
            "history_additions": 1,
            "character_state_changes": delta_validation["counts"]["character_state_changes"],
            "world_state_changes": delta_validation["counts"]["world_state_changes"],
            "outline_metadata_changes": delta_validation["counts"]["outline_progress"],
            "index_changes": foundation_preview["index"],
            "foundation_preview": foundation_preview,
            "writeback_validation": plan_validation,
            "production_before_manifest": before["manifest_sha256"],
            "production_mutations": 0,
            "model_calls": 0,
        }
        artifact_root = self._artifact_root(migration_id)
        artifact_root.mkdir(parents=True, exist_ok=True)
        _write_yaml(artifact_root / "approval.yaml", approval)
        _write_yaml(artifact_root / "state-delta-proposal.yaml", proposal)
        _write_yaml(artifact_root / "state-delta-validation.yaml", delta_validation)
        _write_yaml(artifact_root / "writeback-plan.yaml", plan)
        _write_yaml(artifact_root / "legacy-writeback-preview.yaml", preview)
        after_preview = production_manifest(self.library_root, self.index_root, identity["story_id"])
        if after_preview != before:
            raise WritebackPipelineError(
                "WRITEBACK_DRY_RUN_MUTATED_PRODUCTION", "legacy dry-run changed production"
            )
        transaction_root = artifact_root / "transactions" / str(plan["transaction_id"])
        try:
            stage_transaction(plan, transaction_root)
            journal = commit_staged_transaction(
                plan,
                transaction_root=transaction_root,
                library_root=self.library_root,
                index_root=self.index_root,
            )
            verification = verify_committed_writeback(plan, self.library_root, self.index_root)
            if verification.get("status") != "passed":
                raise WritebackPipelineError(
                    "WRITEBACK_TRANSACTION_FAILED", "legacy post-commit verification failed", details=verification
                )
        except Exception:
            journal_path = transaction_root / "transaction-journal.yaml"
            if journal_path.is_file():
                rollback_transaction(
                    plan,
                    transaction_root=transaction_root,
                    library_root=self.library_root,
                    index_root=self.index_root,
                )
            raise
        non_index_targets = {
            str(operation["target"]): str(operation["proposed_after_hash"])
            for operation in plan["operations"]
            if operation["type"] != "production_index"
        }
        record = {
            "schema_version": LEGACY_RECORD_SCHEMA_VERSION,
            "migration_status": "migrated",
            "migration_id": migration_id,
            "source_draft_path": str(entry["draft_path"]),
            "source_approved_sha256": approved_sha256,
            "story_id": identity["story_id"],
            "timeline_id": identity["timeline_id"],
            "canonical_target": expected_target,
            "canonical_sha256": approval["canonical_content_sha256"],
            "transaction_id": plan["transaction_id"],
            "migrated_at": journal.get("completed_at") or utc_now(),
            "approval_id": approval["approval_id"],
            "committed_non_index_targets": non_index_targets,
            "state_delta_counts": delta_validation["counts"],
            "production_before_manifest": before["manifest_sha256"],
            "production_after_manifest": verification["actual_manifest"],
            "post_commit_verification": verification,
            "source_draft_deleted": False,
            "source_draft_moved": False,
            "model_calls": 0,
        }
        _write_yaml(artifact_root / "legacy-migration-record.yaml", record)
        _write_yaml(artifact_root / "post-commit-verification.yaml", verification)
        return {
            "migration_id": migration_id,
            "status": "migrated",
            "transaction_id": plan["transaction_id"],
            "canonical_sha256": approval["canonical_content_sha256"],
            "state_delta_counts": delta_validation["counts"],
            "verification": verification,
            "model_calls": 0,
            "production_mutations": len(plan["operations"]),
        }


def load_inventory_entries(path: Path) -> list[dict[str, Any]]:
    plan = _read_mapping(path)
    entries = plan.get("entries")
    if not isinstance(entries, list):
        raise WritebackPipelineError("LEGACY_MIGRATION_PLAN_INVALID", "inventory entries are missing")
    return [copy.deepcopy(dict(entry)) for entry in entries if isinstance(entry, Mapping)]


def stable_result_json(value: Mapping[str, Any]) -> str:
    return json.dumps(dict(value), ensure_ascii=False, sort_keys=True, indent=2)
