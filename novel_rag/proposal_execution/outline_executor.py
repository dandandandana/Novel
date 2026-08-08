"""Outline semantic execution and deterministic proposal conversion.

The model sees only the domain prompt and the small internal semantic shape.
Server-owned proposal identity, provenance and edit defaults are attached after
strict semantic parsing, before the existing Outline middleware receives the
editable mapping.
"""

from __future__ import annotations

import copy
import hashlib
import json
from typing import Any, Mapping

from .contracts import (
    DEFAULT_MAX_PROPOSAL_SOURCE_BYTES,
    ProposalExecutionContext,
    ProposalSource,
    validate_source_size,
)
from .semantic import (
    OUTLINE_SEMANTIC_SCHEMA_VERSION,
    OutlineSemanticResult,
    parse_outline_semantic_result,
)


OUTLINE_SEMANTIC_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["schema_version", "documents"],
    "properties": {
        "schema_version": {"type": "string", "enum": [OUTLINE_SEMANTIC_SCHEMA_VERSION]},
        "documents": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "temporary_key",
                    "level",
                    "title",
                    "content",
                    "parent_temporary_key",
                ],
                "properties": {
                    "temporary_key": {"type": "string"},
                    "level": {
                        "type": "string",
                        "enum": ["series", "volume", "chapter", "scene"],
                    },
                    "title": {"type": "string"},
                    "content": {"type": "string"},
                    "parent_temporary_key": {"type": ["string", "null"]},
                    "suggested_coordinate": {
                        "type": ["object", "null"],
                        "additionalProperties": False,
                        "properties": {
                            "volume": {"type": "integer", "minimum": 1},
                            "chapter": {"type": "integer", "minimum": 1},
                            "scene": {"type": "integer", "minimum": 1},
                        },
                    },
                },
            },
        },
    },
}


def _proposal_document_id(upload_sha256: str, temporary_key: str) -> str:
    material = f"{upload_sha256}:{temporary_key}".encode("utf-8")
    return "outline-" + hashlib.sha256(material).hexdigest()[:32]


def _json_mapping(value: Mapping[str, Any]) -> dict[str, Any]:
    """Copy a simple mapping through JSON so adapter output cannot alias input."""

    return json.loads(json.dumps(dict(value), ensure_ascii=False))


class OutlineProposalAdapter:
    """Convert a validated semantic result into an editable Outline proposal."""

    def adapt(
        self,
        result: OutlineSemanticResult,
        source: ProposalSource,
        context: ProposalExecutionContext,
    ) -> dict[str, Any]:
        if not isinstance(result, OutlineSemanticResult):
            raise TypeError("result must be OutlineSemanticResult")
        if not isinstance(source, ProposalSource):
            raise TypeError("source must be ProposalSource")
        if not isinstance(context, ProposalExecutionContext):
            raise TypeError("context must be ProposalExecutionContext")

        documents: list[dict[str, Any]] = []
        for semantic_document in result.documents:
            coordinate = {}
            if semantic_document.suggested_coordinate is not None:
                coordinate = _json_mapping(semantic_document.suggested_coordinate)

            # The existing PlanBuilder accepts this normalized Outline body
            # directly.  It remains editable content; Core supplies all formal
            # identity and version decisions later.
            content: dict[str, Any] = {"summary": semantic_document.content}
            documents.append(
                {
                    "proposal_document_id": _proposal_document_id(
                        source.upload_sha256, semantic_document.temporary_key
                    ),
                    "title": semantic_document.title,
                    "level": semantic_document.level,
                    "outline_id": None,
                    "coordinate_intention": coordinate,
                    "content": content,
                    "operation_intention": "add",
                    "version_intention": "auto_increment",
                    "included": True,
                }
            )

        return {
            "schema_version": "outline-import-v0.1",
            "import_id": context.import_id,
            "source_upload_id": source.upload_id,
            "source_upload_sha256": source.upload_sha256,
            "documents": documents,
        }

    def __call__(
        self,
        result: OutlineSemanticResult,
        source: ProposalSource,
        context: ProposalExecutionContext,
    ) -> dict[str, Any]:
        return self.adapt(result, source, context)


class OutlineProposalExecutor:
    """Run one Outline semantic request and adapt its strict result."""

    def __init__(
        self,
        model_client: Any,
        *,
        adapter: OutlineProposalAdapter | None = None,
        max_source_bytes: int = DEFAULT_MAX_PROPOSAL_SOURCE_BYTES,
        timeout_seconds: float = 240.0,
        logical_model_profile: str = "balanced",
    ) -> None:
        self.model_client = model_client
        self.adapter = adapter or OutlineProposalAdapter()
        self.max_source_bytes = max_source_bytes
        self.timeout_seconds = timeout_seconds
        self.logical_model_profile = logical_model_profile

    def build_prompt(
        self, source: ProposalSource, context: ProposalExecutionContext
    ) -> str:
        scope = json.dumps(source.safe_dict()["target_scope"], ensure_ascii=False, sort_keys=True)
        return "\n\n".join(
            (
                "You are the Outline proposal semantic executor.",
                "Read the supplied source and return one Outline semantic JSON object only.",
                "Suggest editable Outline documents and preserve source meaning. "
                "Use temporary_key values only inside this semantic result; parent_temporary_key "
                "and suggested_coordinate are suggestions, not formal identity decisions.",
                "Never emit proposal_document_id, outline_id, document key or ID, version, "
                "supersedes, included, operation, publication, validation, preview, confirmation, "
                "or Production fields. Do not include explanations or Markdown fences.",
                f"Target scope: {scope}",
                f"Intent: {context.intent}",
                "SOURCE TEXT:\n" + source.text,
            )
        )

    def execute(
        self,
        source: ProposalSource,
        context: ProposalExecutionContext,
    ) -> dict[str, Any]:
        if not isinstance(source, ProposalSource):
            raise TypeError("source must be ProposalSource")
        if not isinstance(context, ProposalExecutionContext):
            raise TypeError("context must be ProposalExecutionContext")
        validate_source_size(
            source,
            max_bytes=self.max_source_bytes,
            call_id=context.call_id,
        )
        response = self.model_client.complete(
            prompt=self.build_prompt(source, context),
            response_schema=copy.deepcopy(OUTLINE_SEMANTIC_SCHEMA),
            logical_profile=context.logical_model_profile,
            timeout_seconds=self.timeout_seconds,
            call_id=context.call_id,
        )
        semantic_result = parse_outline_semantic_result(response.content, call_id=context.call_id)
        return self.adapter.adapt(semantic_result, source, context)


__all__ = [
    "OUTLINE_SEMANTIC_SCHEMA",
    "OutlineProposalAdapter",
    "OutlineProposalExecutor",
]
