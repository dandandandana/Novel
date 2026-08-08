from __future__ import annotations

import copy
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from ..documents import RagDocument, iter_shared_documents, iter_story_documents, load_document, read_yaml_mapping
from ..index import SqliteIndex
from ..layout import shared_index_path, story_index_path
from .contracts import KNOWLEDGE_SCHEMA_VERSION, KnowledgeScope, sha256_bytes, sha256_value
from .errors import KnowledgeError


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _yaml_bytes(value: Mapping[str, Any]) -> bytes:
    return yaml.safe_dump(dict(value), allow_unicode=True, sort_keys=False, width=120).encode("utf-8")


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)


def build_exact_approval(
    plan: Mapping[str, Any],
    *,
    approved_plan_sha256: str,
    documents: Sequence[Mapping[str, str]],
    approved_at: str | None = None,
) -> dict[str, Any]:
    actual_plan_sha256 = sha256_value({key: value for key, value in plan.items() if key != "import_plan_sha256"})
    if plan.get("import_plan_sha256") != actual_plan_sha256:
        raise KnowledgeError("KNOWLEDGE_PLAN_TAMPERED", "Resolved plan 内容与其 hash 不一致")
    if approved_plan_sha256 != plan.get("import_plan_sha256"):
        raise KnowledgeError("KNOWLEDGE_APPROVAL_STALE", "批准的 plan hash 与当前计划不一致")
    expected: dict[str, str] = {}
    for row in plan.get("documents", []):
        if not isinstance(row, Mapping):
            continue
        claimed = str(row["normalized_document_sha256"])
        actual_document_sha256 = sha256_value(row["normalized_document"])
        if claimed != actual_document_sha256:
            raise KnowledgeError(
                "KNOWLEDGE_PLAN_TAMPERED",
                f"normalized document 内容与 hash 不一致: {row.get('proposal_document_id')}",
            )
        expected[str(row["proposal_document_id"])] = claimed
    actual = {
        str(row.get("proposal_document_id")): str(row.get("normalized_document_sha256"))
        for row in documents if isinstance(row, Mapping)
    }
    if actual != expected:
        raise KnowledgeError(
            "KNOWLEDGE_APPROVAL_STALE",
            "批准的文档 hash 集合与当前计划不一致",
            details={"expected": expected, "actual": actual},
        )
    material = {
        "import_id": plan.get("import_id"),
        "approved_plan_sha256": approved_plan_sha256,
        "documents": [{"proposal_document_id": key, "normalized_document_sha256": actual[key]} for key in sorted(actual)],
        "approval_type": "exact_knowledge_plan",
    }
    return {
        "schema_version": KNOWLEDGE_SCHEMA_VERSION,
        **material,
        "approval_id": "ka-" + sha256_value(material)[:24],
        "approved_at": approved_at or utc_now(),
        "production_write_authorized": True,
        "approval_sha256": sha256_value(material),
    }


def validate_exact_approval(plan: Mapping[str, Any], approval: Mapping[str, Any]) -> None:
    if approval.get("approval_type") != "exact_knowledge_plan" or approval.get("production_write_authorized") is not True:
        raise KnowledgeError("KNOWLEDGE_APPROVAL_REQUIRED", "需要 exact Knowledge plan approval")
    expected = build_exact_approval(
        plan,
        approved_plan_sha256=str(approval.get("approved_plan_sha256", "")),
        documents=list(approval.get("documents", [])),
        approved_at=str(approval.get("approved_at", "")) or None,
    )
    for key in ("approval_id", "approval_sha256"):
        if approval.get(key) != expected.get(key):
            raise KnowledgeError("KNOWLEDGE_APPROVAL_STALE", f"approval {key} 与精确计划不一致")


def _scope_documents(library_root: Path, scope: KnowledgeScope) -> list[RagDocument]:
    paths = iter_shared_documents(library_root) if scope.kind == "shared" else iter_story_documents(library_root, scope.story_id)
    return [load_document(path) for path in paths]


def _target_path(library_root: Path, relative: str) -> Path:
    relative_path = Path(relative)
    if relative_path.is_absolute() or ".." in relative_path.parts:
        raise KnowledgeError("KNOWLEDGE_TARGET_INVALID", "Transaction target 必须是知识库内相对路径")
    target = (library_root / relative_path).resolve()
    try:
        target.relative_to(library_root.resolve())
    except ValueError as exc:
        raise KnowledgeError("KNOWLEDGE_TARGET_INVALID", "Transaction target 越过知识库") from exc
    return target


def _prepare_version_map(library_root: Path, plan: Mapping[str, Any]) -> tuple[Path, dict[str, Any]]:
    path = _target_path(library_root, str(plan["version_map_path"]))
    current_hash = sha256_bytes(path.read_bytes()) if path.is_file() else None
    if current_hash != plan.get("version_map_dependency_sha256"):
        raise KnowledgeError("KNOWLEDGE_DEPENDENCY_CHANGED", "version-map 在确认后发生变化")
    value = read_yaml_mapping(path)
    rows = value.setdefault("versions", [])
    if not isinstance(rows, list):
        raise KnowledgeError("KNOWLEDGE_VERSION_MAP_INVALID", "version-map.yaml 的 versions 必须是列表")
    by_family = {str(row.get("document_family")): row for row in rows if isinstance(row, dict)}
    for action in plan.get("documents", []):
        if action.get("duplicate_status") == "EXACT_DUPLICATE":
            continue
        family = str(action["resolved_document_key"])
        row = by_family.get(family)
        replacement = {
            "document_family": family,
            "current": action["normalized_document"]["metadata"]["document_id"],
            "supersedes": [action["resolved_supersedes"]] if action.get("resolved_supersedes") else [],
            "reason": "Knowledge Middleware exact-plan publish",
        }
        if row is None:
            rows.append(replacement)
            by_family[family] = replacement
        else:
            previous = list(row.get("supersedes", []))
            row.clear()
            row.update(replacement)
            row["supersedes"] = list(dict.fromkeys([*replacement["supersedes"], *previous]))
    return path, value


def _prepare_operations(
    library_root: Path,
    index_root: Path,
    plan: Mapping[str, Any],
    scope: KnowledgeScope,
    transaction_root: Path,
) -> list[dict[str, Any]]:
    current_documents = _scope_documents(library_root, scope)
    replacement_paths: set[Path] = set()
    staged_documents: list[RagDocument] = []
    operations: list[dict[str, Any]] = []
    for ordinal, action in enumerate(plan.get("documents", [])):
        if action.get("duplicate_status") == "EXACT_DUPLICATE":
            continue
        target = _target_path(library_root, str(action["resolved_destination"]))
        actual_hash = sha256_bytes(target.read_bytes()) if target.is_file() else None
        if actual_hash != action.get("target_dependency_sha256"):
            raise KnowledgeError("KNOWLEDGE_DEPENDENCY_CHANGED", f"目标在确认后发生变化: {target}")
        replacement_paths.add(target.resolve())
        if target.is_file():
            existing = load_document(target)
            archived = {"metadata": dict(existing.metadata), **existing.body}
            archived["metadata"]["status"] = "deprecated"
            archived_name = f"{target.stem}-v{existing.metadata.get('version', 'unknown')}{target.suffix}"
            archive_target = target.parent / "deprecated" / archived_name
            if archive_target.exists():
                raise KnowledgeError("KNOWLEDGE_VERSION_CONFLICT", f"deprecated 目标已存在: {archive_target}")
            operations.append(_operation(f"archive-{ordinal}", archive_target, _yaml_bytes(archived)))
            staged_documents.append(RagDocument(archive_target, archived["metadata"], {k: v for k, v in archived.items() if k != "metadata"}))
        normalized = copy.deepcopy(action["normalized_document"])
        operations.append(_operation(f"document-{ordinal}", target, _yaml_bytes(normalized), expected=actual_hash))
        staged_documents.append(RagDocument(target, normalized["metadata"], {k: v for k, v in normalized.items() if k != "metadata"}))
    staged_documents.extend(document for document in current_documents if document.path.resolve() not in replacement_paths)

    version_path, version_value = _prepare_version_map(library_root, plan)
    operations.append(_operation("version-map", version_path, _yaml_bytes(version_value), expected=plan.get("version_map_dependency_sha256")))

    index_target = shared_index_path(index_root) if scope.kind == "shared" else story_index_path(index_root, scope.story_id)
    staged_index = transaction_root / "staged" / "scope.db"
    staged_index.parent.mkdir(parents=True, exist_ok=True)
    SqliteIndex(staged_index).rebuild(staged_documents)
    operations.append(_operation("index", index_target, staged_index.read_bytes(), expected=sha256_bytes(index_target.read_bytes()) if index_target.is_file() else None))
    return operations


def _operation(operation_id: str, target: Path, after: bytes, *, expected: str | None = None) -> dict[str, Any]:
    return {
        "operation_id": operation_id,
        "target": str(target),
        "expected_before_sha256": expected,
        "after_sha256": sha256_bytes(after),
        "after": after,
    }


def publish(
    library_root: Path,
    index_root: Path,
    plan: Mapping[str, Any],
    approval: Mapping[str, Any],
    *,
    transaction_root: Path,
    simulate_failure_after: int | None = None,
) -> dict[str, Any]:
    validate_exact_approval(plan, approval)
    scope_data = plan.get("target_scope", {})
    scope = KnowledgeScope(str(scope_data.get("kind")), str(scope_data.get("story_id")), str(scope_data.get("timeline_id")))
    transaction_id = "kt-" + sha256_value({"plan": plan["import_plan_sha256"], "approval": approval["approval_id"]})[:24]
    journal_path = transaction_root / "transaction-journal.yaml"
    if journal_path.is_file():
        existing = read_yaml_mapping(journal_path)
        if existing.get("transaction_id") != transaction_id:
            raise KnowledgeError("KNOWLEDGE_TRANSACTION_CONFLICT", "transaction root 已属于其他事务")
        if existing.get("status") == "COMMITTED":
            return existing
    operations = _prepare_operations(library_root, index_root, plan, scope, transaction_root)
    journal: dict[str, Any] = {
        "schema_version": KNOWLEDGE_SCHEMA_VERSION,
        "transaction_id": transaction_id,
        "import_id": plan.get("import_id"),
        "approval_id": approval.get("approval_id"),
        "status": "PREPARE",
        "operations": [],
        "started_at": utc_now(),
    }
    transaction_root.mkdir(parents=True, exist_ok=True)
    _atomic_write(journal_path, _yaml_bytes(journal))
    try:
        journal["status"] = "COMMITTING"
        if simulate_failure_after == -1:
            raise KnowledgeError("KNOWLEDGE_SIMULATED_FAILURE", "simulated failure before mutation")
        for ordinal, operation in enumerate(operations):
            target = Path(operation["target"])
            current = target.read_bytes() if target.is_file() else None
            current_hash = sha256_bytes(current) if current is not None else None
            if current_hash != operation["expected_before_sha256"]:
                raise KnowledgeError("KNOWLEDGE_CAS_FAILED", f"CAS failed: {target}")
            backup = transaction_root / "backups" / f"{operation['operation_id']}.before"
            if current is not None:
                _atomic_write(backup, current)
                backup_value: str | None = str(backup)
            else:
                backup_value = None
            _atomic_write(target, operation["after"])
            row = {
                "operation_id": operation["operation_id"],
                "target": str(target),
                "before_sha256": current_hash,
                "after_sha256": operation["after_sha256"],
                "backup": backup_value,
                "status": "applied",
            }
            journal["operations"].append(row)
            _atomic_write(journal_path, _yaml_bytes(journal))
            if simulate_failure_after == ordinal:
                raise KnowledgeError("KNOWLEDGE_SIMULATED_FAILURE", f"simulated failure after operation {ordinal}")
        journal["status"] = "COMMITTED"
        journal["completed_at"] = utc_now()
        _atomic_write(journal_path, _yaml_bytes(journal))
        _atomic_write(transaction_root / "completion.marker", (transaction_id + "\n").encode("utf-8"))
        return journal
    except Exception as exc:
        rollback_errors: list[str] = []
        for row in reversed(journal["operations"]):
            target = Path(row["target"])
            try:
                backup_value = row.get("backup")
                if backup_value:
                    _atomic_write(target, Path(str(backup_value)).read_bytes())
                else:
                    target.unlink(missing_ok=True)
                row["status"] = "rolled_back"
            except Exception as rollback_exc:
                rollback_errors.append(str(rollback_exc))
        journal["status"] = "ROLLBACK_FAILED" if rollback_errors else "ROLLED_BACK"
        journal["rollback_errors"] = rollback_errors
        journal["failed_at"] = utc_now()
        _atomic_write(journal_path, _yaml_bytes(journal))
        if rollback_errors:
            raise KnowledgeError("KNOWLEDGE_ROLLBACK_FAILED", "Knowledge publish rollback 验证失败", details={"errors": rollback_errors}) from exc
        if isinstance(exc, KnowledgeError):
            raise
        raise KnowledgeError("KNOWLEDGE_PUBLISH_FAILED", str(exc)) from exc


def verify_publish(
    library_root: Path,
    index_root: Path,
    plan: Mapping[str, Any],
) -> dict[str, Any]:
    scope_data = plan["target_scope"]
    scope = KnowledgeScope(str(scope_data["kind"]), str(scope_data["story_id"]), str(scope_data["timeline_id"]))
    index_path = shared_index_path(index_root) if scope.kind == "shared" else story_index_path(index_root, scope.story_id)
    expected_story = scope.story_id
    connection = sqlite3.connect(index_path)
    try:
        rows = connection.execute("SELECT document_id, source_file, story_id, status FROM documents").fetchall()
        indexed_ids = {str(row[0]) for row in rows}
        cross_story = sum(str(row[2]) != expected_story for row in rows)
        runtime_rows = sum("runtime" in Path(str(row[1])).parts for row in rows)
        quarantine_rows = sum("knowledge-imports" in Path(str(row[1])).parts for row in rows)
        proposal_rows = sum(Path(str(row[1])).name in {"proposal.yaml", "resolved-plan.yaml", "preview.yaml"} for row in rows)
    finally:
        connection.close()
    expected_ids = {str(action["normalized_document"]["metadata"]["document_id"]) for action in plan.get("documents", [])}
    missing = sorted(expected_ids - indexed_ids)
    positive: list[dict[str, Any]] = []
    default_results = []
    sqlite_index = SqliteIndex(index_path)
    for action in plan.get("documents", []):
        for query in action.get("retrieval_queries", []):
            results = sqlite_index.search(str(query), scope.story_id, scope.timeline_id, statuses=["active", "canon"], limit=10)
            default_results.extend(results)
            positive.append({"query": query, "matched": action["normalized_document"]["metadata"]["document_id"] in {r.document_id for r in results}})
    deprecated_retrieved = sum(result.status == "deprecated" for result in default_results)
    draft_retrieved = sum(result.status == "draft" for result in default_results)
    status = "passed" if (
        not missing and cross_story == 0 and runtime_rows == 0
        and quarantine_rows == 0 and proposal_rows == 0
        and deprecated_retrieved == 0 and draft_retrieved == 0
        and all(row["matched"] for row in positive)
    ) else "failed"
    report = {
        "schema_version": KNOWLEDGE_SCHEMA_VERSION,
        "target_scope": scope.as_dict(),
        "document_indexed": not missing,
        "missing_documents": missing,
        "chunk_count": _chunk_count(index_path, expected_ids),
        "positive_queries": positive,
        "isolation_queries": [{"kind": "index_story_identity", "passed": cross_story == 0}],
        "deprecated_retrieved": deprecated_retrieved,
        "draft_retrieved": draft_retrieved,
        "cross_story_leaks": cross_story,
        "runtime_artifact_indexed": runtime_rows,
        "unapproved_proposal_indexed": proposal_rows,
        "quarantine_upload_indexed": quarantine_rows,
        "status": status,
    }
    report["verification_sha256"] = sha256_value(report)
    return report


def rollback_published(transaction_root: Path) -> dict[str, Any]:
    """Restore every applied target from a persisted Knowledge journal."""
    journal_path = transaction_root / "transaction-journal.yaml"
    journal = read_yaml_mapping(journal_path)
    if not journal:
        raise KnowledgeError("KNOWLEDGE_ROLLBACK_FAILED", "缺少 Knowledge transaction journal")
    errors: list[str] = []
    for row in reversed(journal.get("operations", [])):
        if not isinstance(row, Mapping) or row.get("status") not in {"applied", "verified"}:
            continue
        target = Path(str(row["target"]))
        try:
            backup_value = row.get("backup")
            if backup_value:
                backup = Path(str(backup_value))
                raw = backup.read_bytes()
                if sha256_bytes(raw) != row.get("before_sha256"):
                    raise ValueError(f"backup hash mismatch: {backup}")
                _atomic_write(target, raw)
            else:
                target.unlink(missing_ok=True)
            restored = sha256_bytes(target.read_bytes()) if target.is_file() else None
            if restored != row.get("before_sha256"):
                raise ValueError(f"restored hash mismatch: {target}")
            row["status"] = "rolled_back"
        except Exception as exc:
            errors.append(str(exc))
    journal["status"] = "ROLLBACK_FAILED" if errors else "ROLLED_BACK"
    journal["rollback_errors"] = errors
    journal["completed_at"] = utc_now()
    _atomic_write(journal_path, _yaml_bytes(journal))
    if errors:
        raise KnowledgeError("KNOWLEDGE_ROLLBACK_FAILED", "Knowledge rollback 未能恢复全部目标", details={"errors": errors})
    return journal


def _chunk_count(index_path: Path, document_ids: set[str]) -> int:
    if not document_ids:
        return 0
    connection = sqlite3.connect(index_path)
    try:
        marks = ",".join("?" for _ in document_ids)
        return int(connection.execute(f"SELECT COUNT(*) FROM chunks WHERE document_id IN ({marks})", sorted(document_ids)).fetchone()[0])
    finally:
        connection.close()
