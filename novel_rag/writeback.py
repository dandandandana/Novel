from __future__ import annotations

import base64
import copy
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

from .documents import registered_story_ids
from .index import rebuild_isolated_indexes
from .layout import STORY_DATA_DIRS, story_index_path, story_root
from .service import load_valid_documents


APPROVAL_SCHEMA_VERSION = "writeback-approval-v1.0"
STATE_DELTA_SCHEMA_VERSION = "state-delta-proposal-v1.0"
WRITEBACK_PLAN_SCHEMA_VERSION = "writeback-plan-v1.0"
WRITEBACK_JOURNAL_SCHEMA_VERSION = "writeback-journal-v1.0"
CANONICAL_HASH_POLICY = "utf-8-lf-final-newline-v1"

PRODUCTION_DIRS = (*STORY_DATA_DIRS, "registry")
DELTA_GROUPS = (
    "history_events",
    "character_state_changes",
    "world_state_changes",
    "outline_progress",
)
DELTA_ROOTS = {
    "history_events": "history",
    "character_state_changes": "character-state",
    "world_state_changes": "world-state",
    "outline_progress": "outline",
}
COMMIT_ORDER = {
    "canonical_prose": 1,
    "history": 2,
    "character_state": 3,
    "world_state": 4,
    "outline_progress": 5,
    "production_index": 6,
}


class WritebackPipelineError(RuntimeError):
    def __init__(self, code: str, message: str, *, details: Mapping[str, Any] | None = None) -> None:
        self.code = code
        self.details = copy.deepcopy(dict(details or {}))
        super().__init__(message)

    def as_dict(self) -> dict[str, Any]:
        return {
            "writeback_error": {
                "code": self.code,
                "message": str(self),
                "details": copy.deepcopy(self.details),
            }
        }


class SimulatedWritebackCrash(BaseException):
    """Fault-injection signal which deliberately bypasses in-process rollback."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def stable_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_value(value: Any) -> str:
    return sha256_bytes(stable_json(value).encode("utf-8"))


def canonicalize_prose(value: str) -> str:
    normalized = value.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
    return normalized + "\n"


def canonical_content_sha256(value: str) -> str:
    return sha256_bytes(canonicalize_prose(value).encode("utf-8"))


def dump_yaml(value: Mapping[str, Any]) -> bytes:
    return yaml.safe_dump(dict(value), allow_unicode=True, sort_keys=False, width=120).encode("utf-8")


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
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _read_mapping(path: Path) -> dict[str, Any]:
    value = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else {}
    return copy.deepcopy(dict(value)) if isinstance(value, Mapping) else {}


def _safe_relative(value: str) -> Path:
    path = Path(value)
    if path.is_absolute() or not path.parts or any(part in {"", ".", ".."} for part in path.parts):
        raise WritebackPipelineError("WRITEBACK_TARGET_UNAUTHORIZED", f"invalid production target: {value}")
    return path


def _target_key_for_story(path: Path, story_root_path: Path) -> str:
    return "story/" + path.resolve().relative_to(story_root_path.resolve()).as_posix()


def _operation_target_path(operation: Mapping[str, Any], library_root: Path, index_root: Path, story_id: str) -> Path:
    target = str(operation.get("target") or "")
    if target.startswith("@index/"):
        relative = _safe_relative(target[len("@index/"):])
        actual = (index_root / relative).resolve()
        root = index_root.resolve()
    else:
        relative = _safe_relative(target)
        actual = (library_root / relative).resolve()
        root = story_root(library_root, story_id).resolve()
    try:
        actual.relative_to(root)
    except ValueError as exc:
        raise WritebackPipelineError(
            "WRITEBACK_TARGET_UNAUTHORIZED", "production target escapes authorized story/index scope",
            details={"target": target, "root": str(root)},
        ) from exc
    return actual


def production_manifest(library_root: Path, index_root: Path, story_id: str) -> dict[str, Any]:
    library = library_root.resolve()
    index = index_root.resolve()
    root = story_root(library, story_id).resolve()
    files: dict[str, dict[str, Any]] = {}
    for dirname in PRODUCTION_DIRS:
        directory = root / dirname
        if not directory.exists():
            continue
        for path in sorted(directory.rglob("*")):
            if path.is_file():
                key = _target_key_for_story(path, root)
                raw = path.read_bytes()
                files[key] = {"sha256": sha256_bytes(raw), "bytes": len(raw)}
    db = story_index_path(index, story_id)
    if db.is_file():
        raw = db.read_bytes()
        files[f"index/stories/{story_id}.db"] = {"sha256": sha256_bytes(raw), "bytes": len(raw)}
    return {
        "story_id": story_id,
        "files": files,
        "manifest_sha256": sha256_value(files),
    }


def build_approval(
    *,
    task_id: str,
    identity: Mapping[str, Any],
    approved_draft_sha256: str,
    approved_revision_plan_sha256: str,
    approved_reaudit_report_sha256: str,
    approved_action_ids: Sequence[str],
    revised_draft: str,
    approved_at: str | None = None,
) -> dict[str, Any]:
    material = {
        "task_id": task_id,
        "story_id": identity.get("story_id"),
        "timeline_id": identity.get("timeline_id"),
        "approved_draft_sha256": approved_draft_sha256,
        "approved_revision_plan_sha256": approved_revision_plan_sha256,
        "approved_reaudit_report_sha256": approved_reaudit_report_sha256,
        "approved_action_ids": sorted({str(value) for value in approved_action_ids}),
        "approval_type": "exact_artifact",
    }
    approval_id = "approval-" + sha256_value(material)[:24]
    return {
        "schema_version": APPROVAL_SCHEMA_VERSION,
        **material,
        "approval_id": approval_id,
        "canonical_hash_policy": CANONICAL_HASH_POLICY,
        "canonical_content_sha256": canonical_content_sha256(revised_draft),
        "approved_at": approved_at or utc_now(),
        "production_write_authorized": True,
    }


def validate_approval(
    approval: Mapping[str, Any] | None,
    *,
    task_id: str,
    identity: Mapping[str, Any],
    revised_draft: str,
    revised_draft_sha256: str,
    revision_plan_sha256: str,
    reaudit_report_sha256: str,
) -> dict[str, Any]:
    if not isinstance(approval, Mapping):
        raise WritebackPipelineError("APPROVAL_REQUIRED", "exact-artifact user approval is required")
    required = (
        "approval_id", "approved_draft_sha256", "approved_revision_plan_sha256",
        "approved_reaudit_report_sha256", "approved_at",
    )
    missing = [key for key in required if not approval.get(key)]
    if missing or approval.get("approval_type") != "exact_artifact" or approval.get("production_write_authorized") is not True:
        raise WritebackPipelineError("APPROVAL_REQUIRED", "approval object is incomplete", details={"missing": missing})
    if approval.get("task_id") != task_id or approval.get("story_id") != identity.get("story_id") or approval.get("timeline_id") != identity.get("timeline_id"):
        raise WritebackPipelineError("APPROVAL_STALE", "approval identity no longer matches the Runtime task")
    if approval.get("approved_draft_sha256") != revised_draft_sha256:
        raise WritebackPipelineError(
            "APPROVAL_STALE", "approved revised draft artifact changed after approval",
            details={"approved": approval.get("approved_draft_sha256"), "actual": revised_draft_sha256},
        )
    if approval.get("approved_revision_plan_sha256") != revision_plan_sha256 or approval.get("approved_reaudit_report_sha256") != reaudit_report_sha256:
        raise WritebackPipelineError("APPROVAL_STALE", "approval dependencies changed after approval")
    if approval.get("canonical_hash_policy") != CANONICAL_HASH_POLICY or approval.get("canonical_content_sha256") != canonical_content_sha256(revised_draft):
        raise WritebackPipelineError("APPROVAL_STALE", "canonical prose hash no longer matches the approved policy")
    return {
        "status": "passed",
        "approval_id": approval["approval_id"],
        "approved_draft_sha256": revised_draft_sha256,
        "canonical_content_sha256": approval["canonical_content_sha256"],
    }


def empty_state_delta_proposal(*, task_id: str, identity: Mapping[str, Any], approved_draft_sha256: str) -> dict[str, Any]:
    return {
        "schema_version": STATE_DELTA_SCHEMA_VERSION,
        "task_id": task_id,
        "story_id": identity.get("story_id"),
        "timeline_id": identity.get("timeline_id"),
        "source_draft_sha256": approved_draft_sha256,
        "extraction": {"executor": "deterministic-no-change", "model_calls": 0},
        **{name: [] for name in DELTA_GROUPS},
    }


def _evidence_bounds(delta: Mapping[str, Any], text: str) -> tuple[int, int]:
    span = delta.get("evidence_span")
    if isinstance(span, Mapping):
        start, end = span.get("start"), span.get("end")
    elif isinstance(span, Sequence) and not isinstance(span, (str, bytes)) and len(span) == 2:
        start, end = span
    else:
        raise WritebackPipelineError("WRITEBACK_STATE_DELTA_INVALID", "delta evidence_span is missing")
    if not isinstance(start, int) or not isinstance(end, int) or start < 0 or end <= start or end > len(text):
        raise WritebackPipelineError("WRITEBACK_STATE_DELTA_INVALID", "delta evidence_span is outside approved prose")
    return start, end


def _delta_target(delta: Mapping[str, Any], group: str, library_root: Path, story_id: str) -> Path:
    raw = str(delta.get("target") or "")
    relative = _safe_relative(raw)
    if relative.parts[0] == "stories":
        expected_prefix = ("stories", story_id, DELTA_ROOTS[group])
        if tuple(relative.parts[:3]) != expected_prefix:
            raise WritebackPipelineError("WRITEBACK_TARGET_UNAUTHORIZED", "state delta targets an unauthorized production root", details={"target": raw})
        actual = (library_root / relative).resolve()
    else:
        if relative.parts[0] != DELTA_ROOTS[group]:
            raise WritebackPipelineError("WRITEBACK_TARGET_UNAUTHORIZED", "state delta target type does not match its group", details={"target": raw, "group": group})
        actual = (story_root(library_root, story_id) / relative).resolve()
    try:
        actual.relative_to(story_root(library_root, story_id).resolve())
    except ValueError as exc:
        raise WritebackPipelineError("WRITEBACK_TARGET_UNAUTHORIZED", "state delta target escapes the story") from exc
    return actual


def validate_state_delta_proposal(
    proposal: Mapping[str, Any],
    *,
    approved_draft: str,
    approved_draft_sha256: str,
    library_root: Path,
    story_id: str,
    timeline_id: str,
) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    review_required: list[str] = []
    counts = {name: 0 for name in DELTA_GROUPS}
    canonical = canonicalize_prose(approved_draft)
    if proposal.get("story_id") != story_id or proposal.get("timeline_id") != timeline_id:
        errors.append({"code": "IDENTITY_MISMATCH", "message": "proposal story/timeline does not match approval"})
    if proposal.get("source_draft_sha256") != approved_draft_sha256:
        errors.append({"code": "SOURCE_HASH_MISMATCH", "message": "proposal is not bound to the approved draft artifact"})
    seen: set[str] = set()
    for group in DELTA_GROUPS:
        rows = proposal.get(group, [])
        if not isinstance(rows, list):
            errors.append({"code": "INVALID_GROUP", "group": group})
            continue
        for raw in rows:
            counts[group] += 1
            if not isinstance(raw, Mapping):
                errors.append({"code": "INVALID_DELTA", "group": group})
                continue
            delta = dict(raw)
            delta_id = str(delta.get("delta_id") or "")
            if not delta_id or delta_id in seen:
                errors.append({"code": "INVALID_DELTA_ID", "delta_id": delta_id})
                continue
            seen.add(delta_id)
            try:
                start, end = _evidence_bounds(delta, canonical)
                evidence = canonical[start:end]
                expected_evidence_hash = sha256_bytes(evidence.encode("utf-8"))
                if delta.get("evidence_text_hash") != expected_evidence_hash:
                    raise WritebackPipelineError("WRITEBACK_STATE_DELTA_INVALID", "evidence hash mismatch")
                target = _delta_target(delta, group, library_root, story_id)
                operation = str(delta.get("operation") or "")
                if operation not in {"add", "update", "remove", "no_change"}:
                    raise WritebackPipelineError("WRITEBACK_STATE_DELTA_INVALID", "unsupported state delta operation")
                if operation == "remove":
                    raise WritebackPipelineError("WRITEBACK_STATE_DELTA_INVALID", "delete operations are forbidden by the Foundation")
                if operation != "no_change" and "after" not in delta:
                    raise WritebackPipelineError("WRITEBACK_STATE_DELTA_INVALID", "delta after image is missing")
                before_hash = sha256_bytes(target.read_bytes()) if target.is_file() else None
                expected_before_hash = delta.get("expected_before_hash")
                if expected_before_hash != before_hash:
                    raise WritebackPipelineError(
                        "WRITEBACK_DEPENDENCY_CHANGED", "state delta before hash does not match production",
                        details={"target": str(target), "expected": expected_before_hash, "actual": before_hash},
                    )
                if target.is_file() and "before" in delta:
                    current = _read_mapping(target) if target.suffix in {".yaml", ".yml"} else target.read_text(encoding="utf-8")
                    if delta.get("before") != current:
                        raise WritebackPipelineError("WRITEBACK_DEPENDENCY_CHANGED", "state delta before value does not match production")
                if not target.exists() and operation == "update":
                    raise WritebackPipelineError("WRITEBACK_STATE_DELTA_INVALID", "update target does not exist")
                confidence = delta.get("confidence")
                if not isinstance(confidence, (int, float)) or not 0 <= float(confidence) <= 1:
                    raise WritebackPipelineError("WRITEBACK_STATE_DELTA_INVALID", "confidence must be between 0 and 1")
                before_text = stable_json(delta.get("before"))
                after_text = stable_json(delta.get("after"))
                death_tokens = ("deceased", '"dead":true', "死亡", "身亡")
                introduces_death_state = any(
                    token in after_text and token not in before_text
                    for token in death_tokens
                )
                if introduces_death_state and not any(token in evidence for token in ("死", "死亡", "身亡", "deceased", "dead")):
                    raise WritebackPipelineError("WRITEBACK_STATE_DELTA_INVALID", "death state lacks explicit prose evidence")
                if group == "outline_progress" and isinstance(delta.get("after"), Mapping):
                    before = delta.get("before") if isinstance(delta.get("before"), Mapping) else {}
                    after = delta["after"]
                    before_outline = before.get("outline") if isinstance(before, Mapping) else None
                    after_outline = after.get("outline") if isinstance(after, Mapping) else None
                    if before_outline != after_outline:
                        raise WritebackPipelineError("WRITEBACK_STATE_DELTA_INVALID", "writeback may not modify original outline content")
                if delta.get("requires_review") is True and delta.get("required", True) is True:
                    review_required.append(delta_id)
            except WritebackPipelineError as exc:
                errors.append({"code": exc.code, "delta_id": delta_id, "message": str(exc), "details": exc.details})
    status = "passed" if not errors and not review_required else "failed"
    code = None
    if review_required:
        code = "WRITEBACK_REVIEW_REQUIRED"
    elif errors:
        code = "WRITEBACK_STATE_DELTA_INVALID"
    return {
        "status": status,
        "valid": status == "passed",
        "code": code,
        "counts": counts,
        "requires_review": review_required,
        "errors": errors,
    }


def _canonical_target(identity: Mapping[str, Any]) -> str:
    story_id = str(identity["story_id"])
    volume = int(identity.get("volume") or 0)
    chapter = int(identity.get("chapter") or 0)
    scene = identity.get("scene")
    name = f"chapter-{chapter:03d}"
    if scene is not None:
        name += f"-scene-{int(scene):03d}"
    return f"stories/{story_id}/history/volume-{volume:02d}/{name}.yaml"


def _after_image_operation(
    *, operation_id: str, operation_type: str, target: str, content: bytes,
    library_root: Path, index_root: Path, story_id: str, source_evidence: Sequence[str], required: bool = True,
) -> dict[str, Any]:
    probe = {"target": target}
    path = _operation_target_path(probe, library_root, index_root, story_id)
    before = path.read_bytes() if path.is_file() else None
    return {
        "operation_id": operation_id,
        "order": COMMIT_ORDER[operation_type],
        "type": operation_type,
        "target": target,
        "expected_before_hash": sha256_bytes(before) if before is not None else None,
        "proposed_after_hash": sha256_bytes(content),
        "after_image_base64": base64.b64encode(content).decode("ascii"),
        "source_evidence": list(source_evidence),
        "required": required,
        "reversible": True,
        "delete": False,
    }


def _history_document(identity: Mapping[str, Any], prose: str, approval: Mapping[str, Any], existing: Mapping[str, Any]) -> dict[str, Any]:
    story_id = str(identity["story_id"])
    timeline_id = str(identity["timeline_id"])
    volume = int(identity.get("volume") or 0)
    chapter = int(identity.get("chapter") or 0)
    scene = identity.get("scene")
    document = copy.deepcopy(dict(existing)) if isinstance(existing, Mapping) else {}
    metadata = document.setdefault("metadata", {})
    if not isinstance(metadata, dict):
        metadata = {}
        document["metadata"] = metadata
    document_id = str(metadata.get("document_id") or f"history-{story_id}-{timeline_id}-v{volume:02d}-c{chapter:03d}" + (f"-s{int(scene):03d}" if scene is not None else ""))
    metadata.update({
        "document_id": document_id,
        "story_id": story_id,
        "timeline_id": timeline_id,
        "document_type": "history",
        "title": str(metadata.get("title") or f"Volume {volume} Chapter {chapter}"),
        "volume": volume,
        "chapter": chapter,
        "scene": scene,
        "version": str(metadata.get("version") or "1.0"),
        "status": "canon",
        "source_draft_sha256": approval["approved_draft_sha256"],
        "canonical_content_sha256": approval["canonical_content_sha256"],
        "approval_id": approval["approval_id"],
        "source_file": _canonical_target(identity),
    })
    document["content"] = canonicalize_prose(prose)
    return document


def _delta_operation_type(group: str) -> str:
    return {
        "history_events": "history",
        "character_state_changes": "character_state",
        "world_state_changes": "world_state",
        "outline_progress": "outline_progress",
    }[group]


def _build_index_after_image(
    library_root: Path,
    index_root: Path,
    story_id: str,
    operations: Sequence[Mapping[str, Any]],
) -> bytes:
    def issue_fingerprint(issue: Any, root: Path) -> tuple[str, str]:
        path = Path(str(issue.path)).resolve()
        try:
            source = path.relative_to(root.resolve()).as_posix()
        except ValueError:
            source = str(path)
        return source, str(issue.message)

    # A writeback must not make library validation worse.  An unrelated,
    # pre-existing registry issue should not prevent a chapter transaction,
    # though, because repairing it would expand the transaction's authorized
    # production scope.  Compare the overlay against the real production
    # baseline and reject only issues introduced by the proposed after-images.
    _, baseline_issues = load_valid_documents(library_root)
    baseline_issue_fingerprints = {
        issue_fingerprint(issue, library_root) for issue in baseline_issues
    }
    with tempfile.TemporaryDirectory(prefix="novel-writeback-index-") as name:
        temporary = Path(name)
        overlay = temporary / "library"

        def ignore(directory: str, names: list[str]) -> set[str]:
            ignored: set[str] = set()
            current = Path(directory)
            if current.name == "stories":
                return ignored
            if current.name == "runtime":
                ignored.update(names)
            if current.resolve() == library_root.resolve() and "index" in names:
                ignored.add("index")
            return ignored

        shutil.copytree(library_root, overlay, ignore=ignore)
        for operation in operations:
            if str(operation.get("target", "")).startswith("@index/"):
                continue
            target = overlay / _safe_relative(str(operation["target"]))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(base64.b64decode(str(operation["after_image_base64"])))
        documents, issues = load_valid_documents(overlay)
        introduced_issues = [
            issue
            for issue in issues
            if issue_fingerprint(issue, overlay) not in baseline_issue_fingerprints
        ]
        if introduced_issues:
            raise WritebackPipelineError(
                "WRITEBACK_PLAN_INVALID", "proposed production after-images fail document validation",
                details={
                    "issues": [
                        {"path": str(issue.path), "message": issue.message}
                        for issue in introduced_issues
                    ],
                    "unchanged_baseline_issue_count": len(issues) - len(introduced_issues),
                },
            )
        staged_index = temporary / "index"
        rebuild_isolated_indexes(staged_index, documents, registered_story_ids(overlay))
        target = story_index_path(staged_index, story_id)
        if not target.is_file():
            raise WritebackPipelineError("WRITEBACK_PLAN_INVALID", "staged production index was not created")
        # The staged overlay is disposable. Persist canonical production source
        # paths in the database so retrieval never points at Runtime/temp files.
        connection = sqlite3.connect(target)
        try:
            with connection:
                rows = connection.execute("SELECT document_id, source_file FROM documents").fetchall()
                for document_id, source_file in rows:
                    source = Path(str(source_file)).resolve()
                    try:
                        relative = source.relative_to(overlay.resolve())
                    except ValueError as exc:
                        raise WritebackPipelineError(
                            "WRITEBACK_PLAN_INVALID", "staged index contains a source outside the production overlay",
                            details={"source_file": str(source)},
                        ) from exc
                    canonical_source = (library_root.resolve() / relative).resolve()
                    connection.execute(
                        "UPDATE documents SET source_file = ? WHERE document_id = ?",
                        (str(canonical_source), str(document_id)),
                    )
        finally:
            connection.close()
        return target.read_bytes()


def prepare_writeback(
    *,
    approval: Mapping[str, Any],
    revised_draft: str,
    revision_diff: Mapping[str, Any] | Sequence[Any],
    reaudit_report: Mapping[str, Any],
    current_production_manifest: Mapping[str, Any],
    identity: Mapping[str, Any],
    state_delta_proposal: Mapping[str, Any],
    state_delta_validation: Mapping[str, Any],
    library_root: Path,
    index_root: Path,
    task_id: str,
) -> dict[str, Any]:
    if state_delta_validation.get("status") != "passed":
        code = str(state_delta_validation.get("code") or "WRITEBACK_STATE_DELTA_INVALID")
        raise WritebackPipelineError(code, "state delta proposal did not pass validation", details=state_delta_validation)
    story_id = str(identity["story_id"])
    transaction_material = {
        "task_id": task_id,
        "approval_id": approval["approval_id"],
        "approved_draft_sha256": approval["approved_draft_sha256"],
        "production_before": current_production_manifest["manifest_sha256"],
    }
    transaction_id = "writeback-" + sha256_value(transaction_material)[:24]
    canonical_target = _canonical_target(identity)
    canonical_path = library_root / _safe_relative(canonical_target)
    existing = _read_mapping(canonical_path)
    canonical_document = _history_document(identity, revised_draft, approval, existing)
    operations: list[dict[str, Any]] = [
        _after_image_operation(
            operation_id="canonical-prose", operation_type="canonical_prose", target=canonical_target,
            content=dump_yaml(canonical_document), library_root=library_root, index_root=index_root,
            story_id=story_id, source_evidence=[str(approval["approved_draft_sha256"])],
        )
    ]
    for group in DELTA_GROUPS:
        for raw in state_delta_proposal.get(group, []):
            if not isinstance(raw, Mapping) or raw.get("operation") == "no_change":
                continue
            delta = dict(raw)
            target_path = _delta_target(delta, group, library_root, story_id)
            target = target_path.relative_to(library_root.resolve()).as_posix()
            after = delta.get("after")
            content = dump_yaml(after) if isinstance(after, Mapping) else canonicalize_prose(str(after)).encode("utf-8")
            operation = _after_image_operation(
                operation_id=str(delta["delta_id"]), operation_type=_delta_operation_type(group), target=target,
                content=content, library_root=library_root, index_root=index_root, story_id=story_id,
                source_evidence=[str(delta["evidence_text_hash"]), str(approval["approved_draft_sha256"])],
                required=bool(delta.get("required", True)),
            )
            if operation["expected_before_hash"] != delta.get("expected_before_hash"):
                raise WritebackPipelineError("WRITEBACK_DEPENDENCY_CHANGED", "delta CAS hash changed during writeback preparation", details={"delta_id": delta["delta_id"]})
            operations.append(operation)
    index_bytes = _build_index_after_image(library_root, index_root, story_id, operations)
    operations.append(
        _after_image_operation(
            operation_id="production-index", operation_type="production_index",
            target=f"@index/stories/{story_id}.db", content=index_bytes,
            library_root=library_root, index_root=index_root, story_id=story_id,
            source_evidence=[operation["operation_id"] for operation in operations],
        )
    )
    operations.sort(key=lambda row: (int(row["order"]), str(row["operation_id"])))
    expected_files = copy.deepcopy(dict(current_production_manifest.get("files", {})))
    for operation in operations:
        target = str(operation["target"])
        if target.startswith("@index/"):
            key = "index/" + target[len("@index/"):]
        else:
            key = "story/" + (library_root / _safe_relative(target)).resolve().relative_to(story_root(library_root, story_id).resolve()).as_posix()
        expected_files[key] = {
            "sha256": operation["proposed_after_hash"],
            "bytes": len(base64.b64decode(operation["after_image_base64"])),
        }
    expected_after = {"story_id": story_id, "files": expected_files, "manifest_sha256": sha256_value(expected_files)}
    return {
        "schema_version": WRITEBACK_PLAN_SCHEMA_VERSION,
        "transaction_id": transaction_id,
        "task_id": task_id,
        "approval_id": approval["approval_id"],
        "story_id": story_id,
        "timeline_id": identity["timeline_id"],
        "source_artifacts": {
            "approved_draft_sha256": approval["approved_draft_sha256"],
            "release_evidence_sha256": approval["approved_reaudit_report_sha256"],
            "revised_draft_sha256": approval["approved_draft_sha256"],
            "revision_plan_sha256": approval["approved_revision_plan_sha256"],
            "reaudit_sha256": approval["approved_reaudit_report_sha256"],
            "revision_diff_sha256": sha256_value(revision_diff),
            "reaudit_release_allowed": bool((reaudit_report.get("release_decision") or {}).get("release_allowed", False)),
        },
        "production_before": copy.deepcopy(dict(current_production_manifest)),
        "production_expected_after": expected_after,
        "canonical_hash_policy": approval["canonical_hash_policy"],
        "canonical_content_sha256": approval["canonical_content_sha256"],
        "authorized_targets": [str(operation["target"]) for operation in operations],
        "operations": operations,
        "delete_operations_allowed": False,
        "prepared_at": utc_now(),
    }


def validate_writeback_plan(
    plan: Mapping[str, Any],
    *,
    approval: Mapping[str, Any] | None,
    revised_draft: str,
    revised_draft_sha256: str,
    revision_plan_sha256: str,
    reaudit_report_sha256: str,
    reaudit_release_allowed: bool,
    state_delta_validation: Mapping[str, Any],
    current_production_manifest: Mapping[str, Any],
    library_root: Path,
    index_root: Path,
    committed_transaction_ids: Sequence[str] = (),
) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    if not isinstance(approval, Mapping):
        errors.append({"code": "APPROVAL_REQUIRED"})
    else:
        try:
            validate_approval(
                approval, task_id=str(plan.get("task_id")),
                identity={"story_id": plan.get("story_id"), "timeline_id": plan.get("timeline_id")},
                revised_draft=revised_draft, revised_draft_sha256=revised_draft_sha256,
                revision_plan_sha256=revision_plan_sha256, reaudit_report_sha256=reaudit_report_sha256,
            )
        except WritebackPipelineError as exc:
            errors.append({"code": exc.code, "message": str(exc)})
    if not reaudit_release_allowed or plan.get("source_artifacts", {}).get("reaudit_release_allowed") is not True:
        errors.append({"code": "WRITEBACK_PLAN_INVALID", "message": "Re-Audit release gate is closed"})
    if state_delta_validation.get("status") != "passed":
        errors.append({"code": str(state_delta_validation.get("code") or "WRITEBACK_STATE_DELTA_INVALID")})
    if plan.get("transaction_id") in set(committed_transaction_ids):
        errors.append({"code": "WRITEBACK_ALREADY_COMMITTED"})
    if plan.get("production_before", {}).get("manifest_sha256") != current_production_manifest.get("manifest_sha256"):
        errors.append({"code": "WRITEBACK_PRODUCTION_CHANGED"})
    operations = plan.get("operations")
    if not isinstance(operations, list) or not operations:
        errors.append({"code": "WRITEBACK_PLAN_INVALID", "message": "operations are missing"})
        operations = []
    authorized = list(plan.get("authorized_targets", []))
    observed_targets: list[str] = []
    previous_order = 0
    seen_ids: set[str] = set()
    for operation in operations:
        if not isinstance(operation, Mapping):
            errors.append({"code": "WRITEBACK_PLAN_INVALID", "message": "invalid operation"})
            continue
        operation_id = str(operation.get("operation_id") or "")
        target = str(operation.get("target") or "")
        operation_type = str(operation.get("type") or "")
        observed_targets.append(target)
        if not operation_id or operation_id in seen_ids:
            errors.append({"code": "WRITEBACK_PLAN_INVALID", "operation_id": operation_id})
        seen_ids.add(operation_id)
        if operation.get("delete") is True or operation_type == "delete":
            errors.append({"code": "WRITEBACK_PLAN_INVALID", "message": "delete operation is forbidden"})
        if operation_type not in COMMIT_ORDER or int(operation.get("order") or 0) != COMMIT_ORDER.get(operation_type):
            errors.append({"code": "WRITEBACK_PLAN_INVALID", "message": "invalid operation order", "operation_id": operation_id})
        order = int(operation.get("order") or 0)
        if order < previous_order:
            errors.append({"code": "WRITEBACK_PLAN_INVALID", "message": "operations are not in commit order"})
        previous_order = order
        try:
            path = _operation_target_path(operation, library_root, index_root, str(plan.get("story_id")))
            current_hash = sha256_bytes(path.read_bytes()) if path.is_file() else None
            if current_hash != operation.get("expected_before_hash"):
                errors.append({"code": "WRITEBACK_DEPENDENCY_CHANGED", "operation_id": operation_id})
            after = base64.b64decode(str(operation.get("after_image_base64") or ""), validate=True)
            if sha256_bytes(after) != operation.get("proposed_after_hash"):
                errors.append({"code": "WRITEBACK_PLAN_INVALID", "message": "after image hash mismatch", "operation_id": operation_id})
        except (WritebackPipelineError, ValueError) as exc:
            errors.append({"code": getattr(exc, "code", "WRITEBACK_PLAN_INVALID"), "message": str(exc), "operation_id": operation_id})
    if observed_targets != authorized or len(set(authorized)) != len(authorized):
        errors.append({"code": "WRITEBACK_TARGET_UNAUTHORIZED", "message": "authorized targets are not an exact ordered match"})
    if operations and str(operations[-1].get("type")) != "production_index":
        errors.append({"code": "WRITEBACK_PLAN_INVALID", "message": "production index must be updated last"})
    status = "passed" if not errors else "failed"
    return {
        "status": status,
        "valid": status == "passed",
        "code": errors[0]["code"] if errors else None,
        "transaction_id": plan.get("transaction_id"),
        "operation_count": len(operations),
        "authorized_target_count": len(authorized),
        "rollback_complete": all(operation.get("reversible") is True for operation in operations),
        "index_last": bool(operations and operations[-1].get("type") == "production_index"),
        "runtime_artifact_targets": sum("/runtime/" in f"/{target}/" for target in observed_targets),
        "errors": errors,
    }


def build_approved_draft_approval(
    *, task_id: str, identity: Mapping[str, Any], approved_draft: Mapping[str, Any],
    approved_content: str, approval_request_sha256: str, release_evidence_sha256: str,
    approved_action_ids: Sequence[str] = (),
) -> dict[str, Any]:
    """Producer-independent adapter over the unchanged exact-artifact approval core."""
    approval = build_approval(
        task_id=task_id, identity=identity,
        approved_draft_sha256=str(approved_draft["sha256"]),
        approved_revision_plan_sha256=approval_request_sha256,
        approved_reaudit_report_sha256=release_evidence_sha256,
        approved_action_ids=approved_action_ids,
        revised_draft=approved_content,
    )
    approval["approved_draft_artifact"] = {
        key: approved_draft.get(key) for key in ("artifact_id", "artifact_type", "sha256", "producer")
    }
    approval["approval_request_sha256"] = approval_request_sha256
    approval["release_evidence_sha256"] = release_evidence_sha256
    return approval


def validate_approved_draft_approval(
    approval: Mapping[str, Any] | None, *, task_id: str, identity: Mapping[str, Any],
    approved_draft: Mapping[str, Any], approved_content: str,
    approval_request_sha256: str, release_evidence_sha256: str,
) -> dict[str, Any]:
    expected_target = {key: approved_draft.get(key) for key in ("artifact_id", "artifact_type", "sha256", "producer")}
    if not isinstance(approval, Mapping) or approval.get("approved_draft_artifact") != expected_target:
        raise WritebackPipelineError("APPROVAL_STALE", "approval target artifact no longer matches the approved draft")
    return validate_approval(
        approval, task_id=task_id, identity=identity,
        revised_draft=approved_content, revised_draft_sha256=str(approved_draft["sha256"]),
        revision_plan_sha256=approval_request_sha256,
        reaudit_report_sha256=release_evidence_sha256,
    )


def prepare_approved_draft_writeback(
    *, approval: Mapping[str, Any], approved_content: str,
    supporting_diff: Mapping[str, Any] | Sequence[Any], release_evidence: Mapping[str, Any],
    current_production_manifest: Mapping[str, Any], identity: Mapping[str, Any],
    state_delta_proposal: Mapping[str, Any], state_delta_validation: Mapping[str, Any],
    library_root: Path, index_root: Path, task_id: str,
) -> dict[str, Any]:
    return prepare_writeback(
        approval=approval, revised_draft=approved_content, revision_diff=supporting_diff,
        reaudit_report={"release_decision": {"release_allowed": release_evidence.get("release_allowed") is True}, "release_evidence": copy.deepcopy(dict(release_evidence))},
        current_production_manifest=current_production_manifest, identity=identity,
        state_delta_proposal=state_delta_proposal, state_delta_validation=state_delta_validation,
        library_root=library_root, index_root=index_root, task_id=task_id,
    )


def validate_approved_draft_writeback_plan(
    plan: Mapping[str, Any], *, approval: Mapping[str, Any] | None,
    approved_draft: Mapping[str, Any], approved_content: str,
    approval_request_sha256: str, release_evidence_sha256: str, release_allowed: bool,
    state_delta_validation: Mapping[str, Any], current_production_manifest: Mapping[str, Any],
    library_root: Path, index_root: Path, committed_transaction_ids: Sequence[str] = (),
) -> dict[str, Any]:
    return validate_writeback_plan(
        plan, approval=approval, revised_draft=approved_content,
        revised_draft_sha256=str(approved_draft["sha256"]),
        revision_plan_sha256=approval_request_sha256,
        reaudit_report_sha256=release_evidence_sha256,
        reaudit_release_allowed=release_allowed,
        state_delta_validation=state_delta_validation,
        current_production_manifest=current_production_manifest,
        library_root=library_root, index_root=index_root,
        committed_transaction_ids=committed_transaction_ids,
    )


def build_writeback_preview(plan: Mapping[str, Any]) -> dict[str, Any]:
    grouped: dict[str, list[dict[str, Any]]] = {name: [] for name in COMMIT_ORDER}
    creates: list[str] = []
    modifies: list[str] = []
    for operation in plan.get("operations", []):
        if not isinstance(operation, Mapping):
            continue
        row = {
            "operation_id": operation.get("operation_id"),
            "target": operation.get("target"),
            "before_hash": operation.get("expected_before_hash"),
            "after_hash": operation.get("proposed_after_hash"),
        }
        grouped[str(operation.get("type"))].append(row)
        (creates if operation.get("expected_before_hash") is None else modifies).append(str(operation.get("target")))
    return {
        "transaction_id": plan.get("transaction_id"),
        "dry_run": True,
        "model_calls": 0,
        "production_mutations": 0,
        "canonical_prose": grouped["canonical_prose"],
        "history": grouped["history"],
        "character_state": grouped["character_state"],
        "world_state": grouped["world_state"],
        "outline": grouped["outline_progress"],
        "index": {"operations": grouped["production_index"], "affected_documents": [row["target"] for rows in grouped.values() for row in rows if row["target"] and not str(row["target"]).startswith("@index/")]},
        "production_files": {"create": creates, "modify": modifies, "delete": []},
        "unexpected_paths": [],
    }


def initial_transaction_journal(plan: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": WRITEBACK_JOURNAL_SCHEMA_VERSION,
        "transaction_id": plan["transaction_id"],
        "task_id": plan["task_id"],
        "approval_id": plan["approval_id"],
        "status": "PREPARE",
        "production_before_manifest_sha256": plan["production_before"]["manifest_sha256"],
        "production_expected_after_manifest_sha256": plan["production_expected_after"]["manifest_sha256"],
        "operation_order": [operation["operation_id"] for operation in plan["operations"]],
        "operations": [
            {
                "operation_id": operation["operation_id"],
                "target": operation["target"],
                "before_hash": operation["expected_before_hash"],
                "backup_path": None,
                "staged_path": None,
                "staged_after_hash": operation["proposed_after_hash"],
                "commit_status": "pending",
            }
            for operation in plan["operations"]
        ],
        "started_at": utc_now(),
        "completed_at": None,
        "rollback": None,
    }


def _write_journal(path: Path, journal: Mapping[str, Any]) -> None:
    _atomic_write(path, dump_yaml(journal))


def stage_transaction(plan: Mapping[str, Any], transaction_root: Path) -> dict[str, Any]:
    transaction_root.mkdir(parents=True, exist_ok=True)
    journal_path = transaction_root / "transaction-journal.yaml"
    journal = initial_transaction_journal(plan)
    staged_root = transaction_root / "staged"
    backup_root = transaction_root / "backups"
    staged_root.mkdir(exist_ok=True)
    backup_root.mkdir(exist_ok=True)
    by_id = {str(row["operation_id"]): row for row in journal["operations"]}
    for operation in plan["operations"]:
        operation_id = str(operation["operation_id"])
        staged = staged_root / f"{operation_id}.after"
        content = base64.b64decode(str(operation["after_image_base64"]))
        _atomic_write(staged, content)
        if sha256_bytes(staged.read_bytes()) != operation["proposed_after_hash"]:
            raise WritebackPipelineError("WRITEBACK_PLAN_INVALID", "staged after image hash mismatch", details={"operation_id": operation_id})
        by_id[operation_id]["staged_path"] = staged.relative_to(transaction_root).as_posix()
        by_id[operation_id]["commit_status"] = "staged"
    journal["status"] = "STAGE"
    _write_journal(journal_path, journal)
    return journal


def _load_journal(transaction_root: Path) -> dict[str, Any]:
    value = _read_mapping(transaction_root / "transaction-journal.yaml")
    if value.get("schema_version") != WRITEBACK_JOURNAL_SCHEMA_VERSION:
        raise WritebackPipelineError("WRITEBACK_TRANSACTION_FAILED", "transaction journal is missing or invalid")
    return value


def _operation_map(plan: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    return {str(row["operation_id"]): row for row in plan.get("operations", []) if isinstance(row, Mapping)}


def commit_staged_transaction(
    plan: Mapping[str, Any],
    *,
    transaction_root: Path,
    library_root: Path,
    index_root: Path,
    simulate_crash_after: int | None = None,
) -> dict[str, Any]:
    journal_path = transaction_root / "transaction-journal.yaml"
    journal = _load_journal(transaction_root)
    if journal.get("transaction_id") != plan.get("transaction_id"):
        raise WritebackPipelineError("WRITEBACK_TRANSACTION_FAILED", "journal transaction binding mismatch")
    operations = _operation_map(plan)
    journal["status"] = "VALIDATE"
    _write_journal(journal_path, journal)
    for row in journal["operations"]:
        operation = operations[str(row["operation_id"])]
        target = _operation_target_path(operation, library_root, index_root, str(plan["story_id"]))
        current = sha256_bytes(target.read_bytes()) if target.is_file() else None
        expected = operation.get("proposed_after_hash") if row.get("commit_status") in {"applied", "verified"} else operation.get("expected_before_hash")
        if current != expected:
            raise WritebackPipelineError(
                "WRITEBACK_DEPENDENCY_CHANGED", "production dependency changed before commit",
                details={"operation_id": row["operation_id"], "expected": expected, "actual": current},
            )
    journal["status"] = "COMMIT"
    _write_journal(journal_path, journal)
    for ordinal, row in enumerate(journal["operations"], start=1):
        if row.get("commit_status") in {"applied", "verified"}:
            continue
        operation = operations[str(row["operation_id"])]
        target = _operation_target_path(operation, library_root, index_root, str(plan["story_id"]))
        current = target.read_bytes() if target.is_file() else None
        current_hash = sha256_bytes(current) if current is not None else None
        if current_hash != operation.get("expected_before_hash"):
            raise WritebackPipelineError("WRITEBACK_DEPENDENCY_CHANGED", "operation CAS failed", details={"operation_id": row["operation_id"]})
        if current is not None:
            backup = transaction_root / "backups" / f"{row['operation_id']}.before"
            _atomic_write(backup, current)
            row["backup_path"] = backup.relative_to(transaction_root).as_posix()
        else:
            row["backup_path"] = "__missing__"
        staged = transaction_root / str(row["staged_path"])
        _atomic_write(target, staged.read_bytes())
        actual = sha256_bytes(target.read_bytes())
        if actual != operation.get("proposed_after_hash"):
            raise WritebackPipelineError("WRITEBACK_TRANSACTION_FAILED", "atomic replace verification failed", details={"operation_id": row["operation_id"]})
        row["commit_status"] = "applied"
        _write_journal(journal_path, journal)
        if simulate_crash_after == ordinal:
            raise SimulatedWritebackCrash(f"simulated crash after operation {ordinal}")
    journal["status"] = "VERIFY"
    for row in journal["operations"]:
        operation = operations[str(row["operation_id"])]
        target = _operation_target_path(operation, library_root, index_root, str(plan["story_id"]))
        if not target.is_file() or sha256_bytes(target.read_bytes()) != operation["proposed_after_hash"]:
            raise WritebackPipelineError("WRITEBACK_TRANSACTION_FAILED", "post-commit target verification failed", details={"operation_id": row["operation_id"]})
        row["commit_status"] = "verified"
    journal["status"] = "COMMITTED"
    journal["completed_at"] = utc_now()
    _write_journal(journal_path, journal)
    _atomic_write(transaction_root / "completion.marker", (str(plan["transaction_id"]) + "\n").encode("utf-8"))
    return journal


def rollback_transaction(
    plan: Mapping[str, Any],
    *, transaction_root: Path,
    library_root: Path,
    index_root: Path,
) -> dict[str, Any]:
    journal_path = transaction_root / "transaction-journal.yaml"
    journal = _load_journal(transaction_root)
    operations = _operation_map(plan)
    errors: list[dict[str, Any]] = []
    journal["status"] = "ROLLING_BACK"
    _write_journal(journal_path, journal)
    for row in reversed(journal.get("operations", [])):
        if row.get("commit_status") not in {"applied", "verified"}:
            continue
        try:
            operation = operations[str(row["operation_id"])]
            target = _operation_target_path(operation, library_root, index_root, str(plan["story_id"]))
            backup_path = row.get("backup_path")
            if backup_path == "__missing__":
                target.unlink(missing_ok=True)
            elif backup_path:
                backup = transaction_root / str(backup_path)
                expected = operation.get("expected_before_hash")
                if not backup.is_file() or sha256_bytes(backup.read_bytes()) != expected:
                    raise WritebackPipelineError("WRITEBACK_ROLLBACK_FAILED", "backup hash mismatch", details={"operation_id": row["operation_id"]})
                _atomic_write(target, backup.read_bytes())
            row["commit_status"] = "rolled_back"
            _write_journal(journal_path, journal)
        except Exception as exc:
            errors.append({"operation_id": row.get("operation_id"), "message": str(exc)})
    actual = production_manifest(library_root, index_root, str(plan["story_id"]))
    restored = actual["manifest_sha256"] == plan["production_before"]["manifest_sha256"]
    if errors or not restored:
        journal["status"] = "ROLLBACK_FAILED"
        journal["rollback"] = {"status": "failed", "errors": errors, "manifest_restored": restored, "actual_manifest": actual["manifest_sha256"]}
        _write_journal(journal_path, journal)
        raise WritebackPipelineError("WRITEBACK_ROLLBACK_FAILED", "transaction rollback could not restore the production manifest", details=journal["rollback"])
    journal["status"] = "ROLLED_BACK"
    journal["rollback"] = {"status": "passed", "errors": [], "manifest_restored": True, "actual_manifest": actual["manifest_sha256"]}
    journal["completed_at"] = utc_now()
    _write_journal(journal_path, journal)
    return journal


def transaction_effectively_complete(plan: Mapping[str, Any], transaction_root: Path, library_root: Path, index_root: Path) -> bool:
    if not (transaction_root / "transaction-journal.yaml").is_file():
        return False
    for operation in plan.get("operations", []):
        if not isinstance(operation, Mapping):
            return False
        path = _operation_target_path(operation, library_root, index_root, str(plan["story_id"]))
        if not path.is_file() or sha256_bytes(path.read_bytes()) != operation.get("proposed_after_hash"):
            return False
    return True


def verify_committed_writeback(plan: Mapping[str, Any], library_root: Path, index_root: Path) -> dict[str, Any]:
    actual = production_manifest(library_root, index_root, str(plan["story_id"]))
    expected = plan["production_expected_after"]
    expected_files = expected["files"]
    actual_files = actual["files"]
    unexpected = sorted(
        key for key in set(expected_files) | set(actual_files)
        if expected_files.get(key) != actual_files.get(key)
    )
    story_db = story_index_path(index_root, str(plan["story_id"]))
    runtime_rows = 0
    cross_story_rows = 0
    canonical_indexed = False
    if story_db.is_file():
        connection = sqlite3.connect(story_db)
        try:
            rows = connection.execute("SELECT document_id, source_file, story_id FROM documents").fetchall()
        finally:
            connection.close()
        runtime_rows = sum("runtime" in Path(str(row[1])).parts for row in rows)
        cross_story_rows = sum(str(row[2]) != str(plan["story_id"]) for row in rows)
        canonical_target = next((str(row["target"]) for row in plan["operations"] if row.get("type") == "canonical_prose"), "")
        canonical_indexed = any(Path(str(row[1])).resolve() == (library_root / canonical_target).resolve() for row in rows)
    return {
        "status": "passed" if not unexpected and runtime_rows == 0 and cross_story_rows == 0 and canonical_indexed else "failed",
        "expected_changes": len(plan.get("operations", [])),
        "actual_changes": len([key for key, value in actual_files.items() if plan["production_before"].get("files", {}).get(key) != value]),
        "unexpected_changes": unexpected,
        "expected_manifest": expected["manifest_sha256"],
        "actual_manifest": actual["manifest_sha256"],
        "canonical_prose_hash": plan["canonical_content_sha256"],
        "retrieval": {"canonical_document_indexed": canonical_indexed},
        "isolation": {"cross_story_leaks": cross_story_rows},
        "runtime_artifact_indexed": runtime_rows,
    }
