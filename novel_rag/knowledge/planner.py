from __future__ import annotations

import copy
import re
from datetime import date
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Mapping

from ..config import MODULE_METADATA_DEFAULTS, SYSTEM_DOCUMENT_TYPES
from ..documents import (
    RagDocument,
    iter_shared_documents,
    iter_story_documents,
    load_document,
    read_yaml_mapping,
    validate_document,
)
from ..layout import shared_registry_root, shared_root, story_registry_root, story_root
from .contracts import (
    KNOWLEDGE_KIND_TO_DOCUMENT_TYPE,
    KNOWLEDGE_SCHEMA_VERSION,
    PUBLISHABLE_TYPES,
    KnowledgeScope,
    sha256_bytes,
    sha256_value,
)
from .errors import KnowledgeError


DOCUMENT_KEY_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
ENTITY_SLOTS = {
    "character": "characters",
    "world": "world",
    "relationship": "relationships",
    "location": "locations",
    "faction": "factions",
    "ability": "abilities",
    "terminology": "terminology",
}


def _safe_key(value: str) -> str:
    key = value.strip().lower().replace(" ", "-")
    if not DOCUMENT_KEY_PATTERN.fullmatch(key):
        raise KnowledgeError("KNOWLEDGE_DOCUMENT_KEY_INVALID", f"无效 document_key intention: {value!r}")
    return key


def _increment_version(value: str) -> str:
    match = re.fullmatch(r"(\d+)(?:\.(\d+))?", value)
    if not match:
        raise KnowledgeError("KNOWLEDGE_VERSION_CONFLICT", f"无法递增版本: {value!r}")
    return f"{int(match.group(1))}.{int(match.group(2) or 0) + 1}"


def _body(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return copy.deepcopy(value)
    return {"knowledge": {"content": str(value)}}


def _iter_scope_documents(library_root: Path, scope: KnowledgeScope) -> Iterable[RagDocument]:
    paths = iter_shared_documents(library_root) if scope.kind == "shared" else iter_story_documents(library_root, scope.story_id)
    for path in paths:
        yield load_document(path)


def _version_map_path(library_root: Path, scope: KnowledgeScope) -> Path:
    if scope.kind == "shared":
        return shared_registry_root(library_root) / "version-map.yaml"
    return story_registry_root(library_root, scope.story_id) / "version-map.yaml"


def _destination(scope: KnowledgeScope, document_type: str, entity: str, document_key: str) -> PurePosixPath:
    if scope.kind == "shared":
        directory = {
            "rule": "rules", "judgment_spec": "judgment", "generator_spec": "generator",
            "audit_spec": "audit", "style_audit": "style-audit", "style_sample": "style-audit",
        }.get(document_type)
        if directory is None:
            raise KnowledgeError("KNOWLEDGE_TARGET_INVALID", f"shared scope 不支持 {document_type}")
        return PurePosixPath("shared") / directory / "active" / f"{document_key}.yaml"
    if document_type in SYSTEM_DOCUMENT_TYPES:
        directory = {
            "rule": "rules", "judgment_spec": "judgment", "generator_spec": "generator",
            "audit_spec": "audit", "style_audit": "style-audit", "style_sample": "style-audit",
        }[document_type]
        return PurePosixPath("stories") / scope.story_id / "system-overrides" / directory / "active" / f"{document_key}.yaml"
    if document_type == "reference":
        return PurePosixPath("stories") / scope.story_id / "reference" / ENTITY_SLOTS.get(entity, "world") / f"{document_key}.yaml"
    if document_type == "canon":
        return PurePosixPath("stories") / scope.story_id / "canon" / ENTITY_SLOTS.get(entity, "world") / f"{document_key}.yaml"
    raise KnowledgeError("KNOWLEDGE_TARGET_INVALID", f"Foundation 尚不发布 document_type={document_type}")


def validate_proposal(
    proposal: Mapping[str, Any],
    *,
    scope: KnowledgeScope,
    source_upload_sha256: str,
) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    if proposal.get("source_upload_sha256") != source_upload_sha256:
        errors.append({"code": "KNOWLEDGE_SOURCE_STALE", "field": "source_upload_sha256"})
    rows = proposal.get("documents")
    if not isinstance(rows, list) or not rows:
        errors.append({"code": "KNOWLEDGE_PROPOSAL_EMPTY", "field": "documents"})
        rows = []
    seen: set[str] = set()
    included = 0
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            errors.append({"code": "KNOWLEDGE_DOCUMENT_INVALID", "field": f"documents[{index}]"})
            continue
        proposal_id = str(row.get("proposal_document_id", ""))
        if not proposal_id or proposal_id in seen:
            errors.append({"code": "KNOWLEDGE_PROPOSAL_ID_INVALID", "field": f"documents[{index}].proposal_document_id"})
        seen.add(proposal_id)
        if row.get("included", True) is False:
            continue
        included += 1
        kind = str(row.get("knowledge_kind", ""))
        document_type = KNOWLEDGE_KIND_TO_DOCUMENT_TYPE.get(kind)
        if document_type is None:
            errors.append({"code": "KNOWLEDGE_KIND_INVALID", "field": f"documents[{index}].knowledge_kind"})
            continue
        if document_type not in PUBLISHABLE_TYPES:
            errors.append({"code": "KNOWLEDGE_TYPE_NOT_YET_PUBLISHABLE", "field": f"documents[{index}].knowledge_kind"})
        proposed = row.get("proposed_document_type")
        if proposed not in (None, "", document_type):
            errors.append({"code": "KNOWLEDGE_TYPE_MISMATCH", "field": f"documents[{index}].proposed_document_type"})
        if scope.kind == "shared" and document_type not in SYSTEM_DOCUMENT_TYPES:
            errors.append({"code": "KNOWLEDGE_SHARED_TYPE_INVALID", "field": f"documents[{index}].knowledge_kind"})
        if not str(row.get("title", "")).strip():
            errors.append({"code": "KNOWLEDGE_TITLE_REQUIRED", "field": f"documents[{index}].title"})
        if row.get("normalized_content") in (None, "", {}, []):
            errors.append({"code": "KNOWLEDGE_CONTENT_REQUIRED", "field": f"documents[{index}].normalized_content"})
        try:
            _safe_key(str(row.get("document_key_intention") or proposal_id))
        except KnowledgeError as exc:
            errors.append({"code": exc.code, "field": f"documents[{index}].document_key_intention"})
    if included == 0:
        errors.append({"code": "KNOWLEDGE_NO_INCLUDED_DOCUMENTS", "field": "documents"})
    report = {
        "schema_version": KNOWLEDGE_SCHEMA_VERSION,
        "status": "passed" if not errors else "failed",
        "errors": errors,
        "included_documents": included,
    }
    report["validation_sha256"] = sha256_value(report)
    return report


def resolve_import_plan(
    library_root: Path,
    proposal: Mapping[str, Any],
    *,
    scope: KnowledgeScope,
    validation_report: Mapping[str, Any],
) -> dict[str, Any]:
    if validation_report.get("status") != "passed":
        raise KnowledgeError("KNOWLEDGE_VALIDATION_REQUIRED", "Proposal 尚未通过确定性校验")
    documents = list(_iter_scope_documents(library_root, scope))
    by_id = {document.document_id: document for document in documents}
    version_path = _version_map_path(library_root, scope)
    version_map = read_yaml_mapping(version_path)
    rows = version_map.get("versions", [])
    if not isinstance(rows, list):
        raise KnowledgeError("KNOWLEDGE_VERSION_MAP_INVALID", "version-map.yaml 的 versions 必须是列表")
    families = {str(row.get("document_family")): row for row in rows if isinstance(row, dict) and row.get("document_family")}
    actions: list[dict[str, Any]] = []
    structural_conflicts: list[dict[str, Any]] = []
    for proposal_row in proposal.get("documents", []):
        if not isinstance(proposal_row, Mapping) or proposal_row.get("included", True) is False:
            continue
        proposal_id = str(proposal_row["proposal_document_id"])
        document_type = KNOWLEDGE_KIND_TO_DOCUMENT_TYPE[str(proposal_row["knowledge_kind"])]
        key = _safe_key(str(proposal_row.get("document_key_intention") or proposal_id))
        family = key
        current_row = families.get(family)
        current = by_id.get(str(current_row.get("current"))) if current_row else None
        current_version = str(current.metadata.get("version")) if current else None
        version = _increment_version(current_version) if current_version else "1.0"
        entity = str(proposal_row.get("entity") or "world")
        destination = _destination(scope, document_type, entity, key)
        target = (library_root / Path(*destination.parts)).resolve()
        try:
            target.relative_to(library_root.resolve())
        except ValueError as exc:
            raise KnowledgeError("KNOWLEDGE_TARGET_INVALID", "规划目标越过知识库") from exc
        metadata = copy.deepcopy(proposal_row.get("metadata") or {})
        if not isinstance(metadata, dict):
            metadata = {}
        body = _body(proposal_row["normalized_content"])
        user_metadata = {
            key_name: value for key_name, value in metadata.items()
            if key_name not in {
                "story_id", "timeline_id", "document_type", "document_id", "document_key",
                "version", "status", "supersedes", "source", "updated_at",
                "knowledge_content_sha256", "knowledge_import_sha256",
            }
        }
        content_sha = sha256_value({
            "title": str(proposal_row["title"]).strip(),
            "document_type": document_type,
            "entity": entity,
            "metadata": user_metadata,
            "body": body,
        })
        old_content_sha = str(current.metadata.get("knowledge_content_sha256", "")) if current else ""
        version_intention = str(proposal_row.get("version_intention") or "").lower()
        if current and old_content_sha == content_sha:
            duplicate = "EXACT_DUPLICATE"
        elif current and version_intention in {"new", "new_version", "increment", "replace"}:
            duplicate = "NEW_VERSION_REQUIRED"
        elif current:
            duplicate = "SAME_DOCUMENT_KEY"
            structural_conflicts.append({
                "proposal_document_id": proposal_id,
                "kind": "version_intention_required",
                "message": (
                    f"文档 {proposal_id} 使用已有 document_key 但内容已变化，"
                    "必须明确 new_version intention 才能发布新版"
                ),
                "repairable": True,
                "repair": {"kind": "set_version_intention", "value": "new_version"},
            })
        else:
            duplicate = "NONE"
        if duplicate == "EXACT_DUPLICATE" and current is not None:
            version = current_version or version
        document_id = current.document_id if duplicate == "EXACT_DUPLICATE" and current is not None else f"{key}-v{version}"
        metadata.update({
            "story_id": scope.story_id,
            "timeline_id": scope.timeline_id,
            "document_type": document_type,
            "document_id": document_id,
            "document_key": key,
            "title": str(proposal_row["title"]).strip(),
            "entity": entity,
            "version": version,
            "status": "active" if document_type == "reference" else "canon",
            "supersedes": current.document_id if current else None,
            "source": "knowledge_import",
            "updated_at": date.today().isoformat(),
            "knowledge_content_sha256": content_sha,
        })
        if duplicate == "EXACT_DUPLICATE" and current is not None:
            metadata = copy.deepcopy(current.metadata)
            body = copy.deepcopy(current.body)
        candidate = RagDocument(target, metadata, body)
        schema_errors = validate_document(candidate)
        if schema_errors:
            defaults = MODULE_METADATA_DEFAULTS.get(document_type)
            missing_module_fields = any("必须包含 metadata." in error for error in schema_errors)
            repair = (
                {"kind": "fill_module_metadata", "fields": defaults}
                if defaults and missing_module_fields
                else None
            )
            structural_conflicts.append({
                "proposal_document_id": proposal_id,
                "kind": "schema",
                "errors": schema_errors,
                "message": f"文档 {proposal_id} 未通过结构校验：{'；'.join(schema_errors)}",
                "repairable": repair is not None,
                "repair": repair,
            })
        normalized = {"metadata": metadata, **body}
        normalized_sha = sha256_value(normalized)
        expected_hash = sha256_bytes(target.read_bytes()) if target.is_file() else None
        if target.is_file() and current is None:
            structural_conflicts.append({
                "proposal_document_id": proposal_id,
                "kind": "destination_collision",
                "destination": destination.as_posix(),
                "message": f"文档 {proposal_id} 的目标位置已存在文件：{destination.as_posix()}",
            })
        metadata["knowledge_import_sha256"] = normalized_sha
        normalized = {"metadata": metadata, **body}
        normalized_sha = sha256_value(normalized)
        actions.append({
            "proposal_document_id": proposal_id,
            "title": metadata["title"],
            "document_type": document_type,
            "resolved_destination": destination.as_posix(),
            "resolved_document_key": key,
            "current_document_id": current.document_id if current else None,
            "current_version": current_version,
            "proposed_version": version,
            "resolved_supersedes": current.document_id if current else None,
            "duplicate_status": duplicate,
            "target_dependency_sha256": expected_hash,
            "normalized_document": normalized,
            "normalized_document_sha256": normalized_sha,
            "approval_policy": "exact_plan",
            "index_policy": "target_scope_only",
            "semantic_conflict_advisories": list(proposal_row.get("semantic_conflict_advisories") or []),
            "retrieval_queries": list(proposal_row.get("retrieval_queries") or []),
        })
    plan = {
        "schema_version": KNOWLEDGE_SCHEMA_VERSION,
        "import_id": proposal.get("import_id"),
        "target_scope": scope.as_dict(),
        "source_upload_sha256": proposal.get("source_upload_sha256"),
        "validation_sha256": validation_report.get("validation_sha256"),
        "version_map_path": version_path.relative_to(library_root).as_posix(),
        "version_map_dependency_sha256": sha256_bytes(version_path.read_bytes()) if version_path.is_file() else None,
        "documents": actions,
        "structural_conflicts": structural_conflicts,
        "approval_required": True,
    }
    plan["import_plan_sha256"] = sha256_value(plan)
    return plan
