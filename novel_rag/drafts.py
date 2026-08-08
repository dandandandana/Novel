from __future__ import annotations

import copy
import difflib
import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence


ACTIVE_DRAFT_SCHEMA_VERSION = "active-draft-v1.0"
AUTHOR_EDIT_SCHEMA_VERSION = "author-edit-v1.0"
ARTIFACT_INVALIDATION_SCHEMA_VERSION = "artifact-invalidation-v1.0"
APPROVAL_REQUEST_SCHEMA_VERSION = "approval-request-v1.1"

DRAFT_PRODUCERS = {
    "rendered_draft": "generator",
    "revised_draft": "reviser",
    "author_edited_draft": "author",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def stable_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_value(value: Any) -> str:
    return sha256_bytes(stable_json(value).encode("utf-8"))


def normalize_draft_content(value: str) -> str:
    """Apply the canonical UTF-8/LF/final-newline draft text policy."""

    if not isinstance(value, str):
        raise TypeError("edited_content must be text")
    normalized = value.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
    if not normalized.strip():
        raise ValueError("edited_content must not be empty")
    return normalized + "\n"


def draft_reference(
    record: Mapping[str, Any],
    *,
    producer: str | None = None,
    base_artifact_id: str | None = None,
) -> dict[str, Any]:
    artifact_type = str(record.get("artifact_type") or "")
    resolved_producer = producer or DRAFT_PRODUCERS.get(artifact_type)
    if resolved_producer not in set(DRAFT_PRODUCERS.values()):
        raise ValueError(f"unsupported draft producer: {resolved_producer}")
    if artifact_type not in DRAFT_PRODUCERS:
        raise ValueError(f"unsupported draft artifact type: {artifact_type}")
    return {
        "schema_version": ACTIVE_DRAFT_SCHEMA_VERSION,
        "artifact_id": str(record["artifact_id"]),
        "artifact_type": artifact_type,
        "sha256": str(record["sha256"]),
        "producer": resolved_producer,
        "base_artifact_id": base_artifact_id,
        "activated_at": utc_now(),
    }


def build_author_edit_diff(
    *,
    task_id: str,
    author_edit_id: str,
    base_artifact: Mapping[str, Any],
    edited_artifact: Mapping[str, Any],
    base_content: str,
    edited_content: str,
    created_at: str | None = None,
) -> dict[str, Any]:
    before = base_content.splitlines()
    after = edited_content.splitlines()
    matcher = difflib.SequenceMatcher(a=before, b=after, autojunk=False)
    hunks: list[dict[str, Any]] = []
    counts = {"inserted_lines": 0, "deleted_lines": 0, "replaced_hunks": 0}
    for tag, old_start, old_end, new_start, new_end in matcher.get_opcodes():
        if tag == "equal":
            continue
        old_count = old_end - old_start
        new_count = new_end - new_start
        counts["deleted_lines"] += old_count
        counts["inserted_lines"] += new_count
        counts["replaced_hunks"] += 1
        hunks.append(
            {
                "operation": tag,
                "base": {"line_start": old_start + 1, "line_count": old_count},
                "edited": {"line_start": new_start + 1, "line_count": new_count},
                "base_lines": before[old_start:old_end],
                "edited_lines": after[new_start:new_end],
            }
        )
    unified = list(
        difflib.unified_diff(
            before,
            after,
            fromfile=str(base_artifact["artifact_id"]),
            tofile=str(edited_artifact["artifact_id"]),
            lineterm="",
        )
    )
    return {
        "schema_version": AUTHOR_EDIT_SCHEMA_VERSION,
        "task_id": task_id,
        "author_edit_id": author_edit_id,
        "base": {
            "artifact_id": str(base_artifact["artifact_id"]),
            "sha256": str(base_artifact["sha256"]),
        },
        "edited": {
            "artifact_id": str(edited_artifact["artifact_id"]),
            "sha256": str(edited_artifact["sha256"]),
        },
        "summary": {**counts, "changed": base_content != edited_content},
        "hunks": hunks,
        "unified_diff": unified,
        "scope_limited": False,
        "created_at": created_at or utc_now(),
    }


def build_artifact_invalidation(
    *,
    task_id: str,
    caused_by: Mapping[str, Any],
    invalidated_artifact_ids: Sequence[str],
    created_at: str | None = None,
) -> dict[str, Any]:
    ids = list(dict.fromkeys(str(value) for value in invalidated_artifact_ids if value))
    material = {
        "task_id": task_id,
        "caused_by_artifact_id": str(caused_by["artifact_id"]),
        "caused_by_sha256": str(caused_by["sha256"]),
        "invalidated_artifact_ids": ids,
        "reason": "AUTHOR_EDIT_SUPERSEDED_DRAFT",
    }
    return {
        "schema_version": ARTIFACT_INVALIDATION_SCHEMA_VERSION,
        "invalidation_id": "invalidation-" + sha256_value(material)[:24],
        "task_id": task_id,
        "caused_by": {
            "artifact_id": material["caused_by_artifact_id"],
            "sha256": material["caused_by_sha256"],
        },
        "invalidated_artifact_ids": ids,
        "reason": material["reason"],
        "created_at": created_at or utc_now(),
    }


def build_approval_request(
    *,
    task_id: str,
    active_draft: Mapping[str, Any],
    release_evidence: Mapping[str, Any],
    supporting_artifact_ids: Sequence[str] = (),
) -> dict[str, Any]:
    request = {
        "version": APPROVAL_REQUEST_SCHEMA_VERSION,
        "task_id": task_id,
        "approval_target_artifact": {
            key: active_draft.get(key)
            for key in ("artifact_id", "artifact_type", "sha256", "producer")
        },
        "release_evidence": copy.deepcopy(dict(release_evidence)),
        "supporting_artifact_ids": list(dict.fromkeys(str(value) for value in supporting_artifact_ids)),
        "release_allowed": True,
        "production_write_performed": False,
        "approval_must_bind_exact_draft_sha256": True,
        "created_at": utc_now(),
    }
    request["approval_request_sha256"] = sha256_value(request)
    return request


def validate_approval_request(
    request: Mapping[str, Any],
    *,
    task_id: str,
    active_draft: Mapping[str, Any],
) -> dict[str, Any]:
    target = request.get("approval_target_artifact")
    evidence = request.get("release_evidence")
    expected = {
        key: active_draft.get(key)
        for key in ("artifact_id", "artifact_type", "sha256", "producer")
    }
    valid_hash = request.get("approval_request_sha256") == sha256_value(
        {key: copy.deepcopy(value) for key, value in request.items() if key != "approval_request_sha256"}
    )
    errors: list[str] = []
    if request.get("version") != APPROVAL_REQUEST_SCHEMA_VERSION or request.get("task_id") != task_id:
        errors.append("approval request identity mismatch")
    if target != expected:
        errors.append("approval target is not the active draft")
    if not isinstance(evidence, Mapping) or evidence.get("release_allowed") is not True:
        errors.append("release evidence is not open")
    if request.get("release_allowed") is not True:
        errors.append("approval request release gate is closed")
    if not valid_hash:
        errors.append("approval request hash mismatch")
    if errors:
        return {"status": "failed", "errors": errors}
    return {
        "status": "passed",
        "release_allowed": True,
        "approved_draft_sha256": active_draft.get("sha256"),
        "production_write_performed": False,
        "index_write_performed": False,
    }
