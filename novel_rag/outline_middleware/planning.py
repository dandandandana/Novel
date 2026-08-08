from __future__ import annotations

import copy
import difflib
import hashlib
from pathlib import Path
from typing import Any, Mapping

import yaml

from novel_rag.outline import (
    WORKSPACE_ROOT,
    OutlineError,
    ParsedOutlineSource,
    normalize_outline_document,
    plan_outline_import,
)

from .contracts import OUTLINE_IMPORT_SCHEMA_VERSION, OutlineMiddlewareError, OutlineScope, sha256_value


def _bytes_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "absent"


class OutlinePlanBuilder:
    """Translate editable proposals into plans decided by the existing Outline Core."""

    def __init__(self, library_root: Path) -> None:
        self.library_root = library_root

    def build(
        self,
        import_id: str,
        scope: OutlineScope,
        receipt: Mapping[str, Any],
        proposal: Mapping[str, Any],
    ) -> dict[str, Any]:
        included = [row for row in proposal.get("documents", []) if isinstance(row, Mapping) and row.get("included", True)]
        if not included:
            raise OutlineMiddlewareError("OUTLINE_PROPOSAL_INVALID", "At least one Outline document must be included.")
        prepared = self._prepare_documents(scope, receipt, included)
        replacement_count, core_new_version = self._batch_version(prepared)
        core_plan = plan_outline_import(
            self.library_root,
            [entry["input_document"] for entry in prepared],
            replace=replacement_count > 0,
            new_version=core_new_version,
        )
        document_rows = self._resolve_rows(prepared, core_plan.actions)
        material = {
            "schema_version": OUTLINE_IMPORT_SCHEMA_VERSION,
            "import_id": import_id,
            "target_scope": scope.as_dict(),
            "source_upload_id": receipt["upload_id"],
            "source_upload_sha256": receipt["upload_sha256"],
            "version_map_dependency_sha256": _bytes_sha(core_plan.version_map_path),
            "core_arguments": {"replace": replacement_count > 0, "new_version": core_new_version},
            "documents": [self._hash_material(row) for row in document_rows],
        }
        return {
            **material,
            "documents": document_rows,
            "outline_import_plan_sha256": sha256_value(material),
        }

    def _prepare_documents(
        self,
        scope: OutlineScope,
        receipt: Mapping[str, Any],
        included: list[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        prepared = []
        for row in included:
            document = self._normalize_document(scope, receipt, row)
            operation = str(row.get("operation_intention", "add"))
            if operation not in {"add", "replace"}:
                raise OutlineMiddlewareError("OUTLINE_PROPOSAL_INVALID", "operation_intention must be add or replace.")
            new_version = self._requested_version(row, operation)
            individual = plan_outline_import(
                self.library_root,
                [document],
                replace=operation == "replace",
                new_version=new_version,
            )
            action = individual.actions[0]
            if operation == "replace" and action.status == "created":
                raise OutlineMiddlewareError("OUTLINE_REPLACE_TARGET_MISSING", "Replace requires an existing Outline target.")
            prepared.append({
                "proposal": dict(row),
                "input_document": document,
                "operation": operation,
                "requested_version": new_version,
                "individual_action": action,
            })
        return prepared

    @staticmethod
    def _batch_version(prepared: list[dict[str, Any]]) -> tuple[int, str | None]:
        replacements = [entry for entry in prepared if entry["operation"] == "replace"]
        exact = [entry["requested_version"] for entry in replacements if entry["requested_version"]]
        if len(set(exact)) > 1 or (exact and len(exact) != len(replacements)):
            raise OutlineMiddlewareError(
                "OUTLINE_BATCH_VERSION_CONFLICT",
                "Outline Core accepts one explicit new_version per atomic batch; split this proposal or use one shared version.",
            )
        return len(replacements), exact[0] if exact else None

    def _resolve_rows(self, prepared: list[dict[str, Any]], actions: list[Any]) -> list[dict[str, Any]]:
        by_key = {action.document["metadata"]["document_key"]: action for action in actions}
        rows = []
        for entry in prepared:
            proposal = entry["proposal"]
            action = by_key[entry["input_document"]["metadata"]["document_key"]]
            if action.status != entry["individual_action"].status:
                raise OutlineMiddlewareError("OUTLINE_PLAN_CONFLICT", "Batch planning changed an individual Core action.")
            current = self._safe_document(action.existing.metadata, action.existing.body.get("outline", {})) if action.existing else None
            proposed = self._safe_document(action.document["metadata"], action.document["outline"])
            rows.append({
                "proposal_document_id": str(proposal["proposal_document_id"]),
                "normalized_document_sha256": sha256_value(action.document),
                "resolved_level": action.document["metadata"]["outline_level"],
                "resolved_coordinate": self._coordinate(action.document["metadata"]),
                "operation": action.status,
                "operation_intention": entry["operation"],
                "current_version": action.existing.metadata.get("version") if action.existing else None,
                "proposed_version": action.document["metadata"].get("version"),
                "target_dependency_sha256": _bytes_sha(action.target),
                "validation_status": "valid",
                "diff": self._diff(current, proposed),
                "input_document": entry["input_document"],
                "resolved_document": action.document,
            })
        return rows

    @staticmethod
    def _normalize_document(scope: OutlineScope, receipt: Mapping[str, Any], row: Mapping[str, Any]) -> dict[str, Any]:
        coordinate = row.get("coordinate_intention", {})
        if not isinstance(coordinate, Mapping):
            raise OutlineMiddlewareError("OUTLINE_PROPOSAL_INVALID", "coordinate_intention must be an object.")
        content = row.get("content")
        if isinstance(content, Mapping):
            body = content.get("outline", content)
            if not isinstance(body, Mapping):
                raise OutlineMiddlewareError("OUTLINE_PROPOSAL_INVALID", "Structured Outline content must be an object.")
            parsed_data: dict[str, Any] = {"metadata": {}, "outline": copy.deepcopy(dict(body))}
            raw_text = yaml.safe_dump(dict(body), allow_unicode=True, sort_keys=True)
        elif isinstance(content, str) and content.strip():
            parsed_data, raw_text = {"_natural_text": content.strip()}, content.strip()
        else:
            raise OutlineMiddlewareError("OUTLINE_PROPOSAL_INVALID", "Outline content must be non-empty text or an object.")
        source = WORKSPACE_ROOT / ".upload-source" / f"{receipt['upload_id']}-{receipt['safe_filename']}"
        parsed = ParsedOutlineSource(source, parsed_data, raw_text, f"proposal:{row['proposal_document_id']}")
        try:
            return normalize_outline_document(
                parsed,
                story_id=scope.story_id,
                timeline_id=scope.timeline_id,
                level=str(row.get("level", "")),
                volume=coordinate.get("volume"),
                chapter=coordinate.get("chapter"),
                scene=coordinate.get("scene"),
                title=str(row.get("title")) if row.get("title") else None,
                outline_id=str(row.get("outline_id")) if row.get("outline_id") else None,
                version=str(row.get("version")) if row.get("version") else None,
                status="active",
            )
        except OutlineError as exc:
            raise OutlineMiddlewareError("OUTLINE_VALIDATION_FAILED", str(exc)) from exc

    @staticmethod
    def _requested_version(row: Mapping[str, Any], operation: str) -> str | None:
        intention = row.get("version_intention")
        if operation != "replace":
            return None
        if intention is None:
            raise OutlineMiddlewareError("OUTLINE_VERSION_INTENTION_REQUIRED", "Replace requires explicit version_intention.")
        if isinstance(intention, Mapping):
            mode = str(intention.get("mode", ""))
            if mode == "exact":
                value = str(intention.get("version", ""))
                if not value:
                    raise OutlineMiddlewareError("OUTLINE_VERSION_INTENTION_REQUIRED", "Exact version intention requires version.")
                return value
            if mode == "auto_increment":
                return None
        if str(intention) in {"new_version", "auto_increment"}:
            return str(row.get("proposed_version")) if row.get("proposed_version") else None
        raise OutlineMiddlewareError("OUTLINE_VERSION_INTENTION_REQUIRED", "Unsupported version_intention.")

    @staticmethod
    def _safe_document(metadata: Mapping[str, Any], outline: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "metadata": {key: metadata.get(key) for key in (
                "document_id", "document_key", "story_id", "timeline_id", "outline_level",
                "outline_id", "title", "volume", "chapter", "scene", "version", "status", "supersedes",
            )},
            "outline": copy.deepcopy(dict(outline)),
        }

    @staticmethod
    def _coordinate(metadata: Mapping[str, Any]) -> dict[str, Any]:
        return {key: metadata.get(key) for key in ("series", "volume", "chapter", "scene") if metadata.get(key) is not None}

    @staticmethod
    def _diff(current: Mapping[str, Any] | None, proposed: Mapping[str, Any]) -> dict[str, Any]:
        before = "" if current is None else yaml.safe_dump(dict(current), allow_unicode=True, sort_keys=True)
        after = yaml.safe_dump(dict(proposed), allow_unicode=True, sort_keys=True)
        return {
            "kind": "create" if current is None else ("unchanged" if before == after else "replace"),
            "unified": "".join(difflib.unified_diff(
                before.splitlines(keepends=True), after.splitlines(keepends=True),
                fromfile="Current", tofile="Proposed",
            )),
        }

    @staticmethod
    def _hash_material(row: Mapping[str, Any]) -> dict[str, Any]:
        keys = (
            "proposal_document_id", "normalized_document_sha256", "resolved_level",
            "resolved_coordinate", "operation", "operation_intention", "current_version",
            "proposed_version", "target_dependency_sha256",
        )
        return {key: row[key] for key in keys}
