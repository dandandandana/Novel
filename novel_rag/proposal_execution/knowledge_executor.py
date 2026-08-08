"""Knowledge proposal semantic execution and deterministic adaptation.

This module stops at the editable proposal boundary.  Formal document identity,
version resolution, publication and indexing remain owned by the Knowledge
Planner/transaction layers.
"""

from __future__ import annotations

import copy
from typing import Any, Mapping

from ..knowledge.contracts import (
    KNOWLEDGE_KIND_TO_DOCUMENT_TYPE,
    KNOWLEDGE_SCHEMA_VERSION,
    KnowledgeProposalRequest,
    allowed_knowledge_kinds,
    sha256_value,
)
from ..proposal_shared.contracts import (
    DEFAULT_MAX_PROPOSAL_SOURCE_BYTES,
    ProposalExecutionContext,
    ProposalExecutionFailure,
    ProposalSource,
    validate_source_size,
)
from .semantic import (
    KNOWLEDGE_SEMANTIC_SCHEMA_VERSION,
    KnowledgeSemanticResult,
    parse_knowledge_semantic_result,
)


KNOWLEDGE_SEMANTIC_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["schema_version", "documents"],
    "properties": {
        "schema_version": {"type": "string", "enum": [KNOWLEDGE_SEMANTIC_SCHEMA_VERSION]},
        "documents": {
            "type": "array",
            "minItems": 1,
            "maxItems": 256,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["temporary_key", "title", "content", "knowledge_kind"],
                "properties": {
                    "temporary_key": {"type": "string"},
                    "title": {"type": "string"},
                    "content": {"type": "string"},
                    "knowledge_kind": {"type": "string"},
                    "entity": {"type": ["string", "null"]},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "suggested_dependencies": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "semantic_conflict_advisory": {"type": ["string", "null"]},
                },
            },
        },
    },
}


def _failure(
    code: str,
    message: str,
    *,
    call_id: str,
    provider_error_category: str = "semantic_contract",
) -> ProposalExecutionFailure:
    return ProposalExecutionFailure(
        code,
        message,
        retryable=False,
        call_id=call_id,
        provider_error_category=provider_error_category,
    )


class KnowledgeProposalAdapter:
    """Convert a strict semantic result into an editable proposal mapping."""

    @staticmethod
    def _proposal_document_id(
        context: ProposalExecutionContext,
        source: ProposalSource,
        temporary_key: str,
    ) -> str:
        material = {
            "namespace": "knowledge-proposal-document",
            "import_id": context.import_id,
            "source_upload_sha256": source.upload_sha256,
            "temporary_key": temporary_key,
        }
        return "knowledge-" + sha256_value(material)[:24]

    @staticmethod
    def _provenance(
        context: ProposalExecutionContext,
        source: ProposalSource,
        source_size_bytes: int,
        semantic_schema_version: str,
    ) -> dict[str, Any]:
        # This is a detached server-owned receipt.  The service update boundary
        # treats it as read-only; no model field is copied into it.
        return {
            "producer": "knowledge_proposal_executor",
            "semantic_schema_version": semantic_schema_version,
            "import_id": context.import_id,
            "command_id": context.command_id,
            "call_id": context.call_id,
            "source_upload_id": source.upload_id,
            "source_upload_sha256": source.upload_sha256,
            "source_size_bytes": source_size_bytes,
            "target_scope": source.safe_dict()["target_scope"],
            "upload_intent": source.upload_intent,
        }

    def adapt(
        self,
        result: KnowledgeSemanticResult,
        request: KnowledgeProposalRequest,
        *,
        source_size_bytes: int | None = None,
    ) -> dict[str, Any]:
        if not isinstance(result, KnowledgeSemanticResult):
            raise TypeError("result must be KnowledgeSemanticResult")
        if not isinstance(request, KnowledgeProposalRequest):
            raise TypeError("request must be KnowledgeProposalRequest")
        allowed = frozenset(request.allowed_kinds)
        if not allowed:
            raise _failure(
                "KNOWLEDGE_ALLOWED_KINDS_REQUIRED",
                "Server must provide at least one allowed Knowledge kind.",
                call_id=request.context.call_id,
            )
        authoritative = allowed_knowledge_kinds(
            request.context.scope_kind,
            request.capabilities,
        )
        if not allowed.issubset(authoritative):
            raise _failure(
                "KNOWLEDGE_ALLOWED_KINDS_INVALID",
                "Server-provided Knowledge kinds exceed the scope authority.",
                call_id=request.context.call_id,
            )
        measured = (
            validate_source_size(request.source, call_id=request.context.call_id)
            if source_size_bytes is None
            else source_size_bytes
        )
        provenance = self._provenance(
            request.context,
            request.source,
            measured,
            result.schema_version,
        )
        documents: list[dict[str, Any]] = []
        for document in result.documents:
            if document.knowledge_kind not in allowed:
                raise _failure(
                    "KNOWLEDGE_KIND_NOT_ALLOWED",
                    "Semantic output contains a Knowledge kind not allowed by the server.",
                    call_id=request.context.call_id,
                )
            proposal_document_id = self._proposal_document_id(
                request.context,
                request.source,
                document.temporary_key,
            )
            advisories = (
                [document.semantic_conflict_advisory]
                if document.semantic_conflict_advisory is not None
                else []
            )
            documents.append({
                "proposal_document_id": proposal_document_id,
                "title": document.title,
                "knowledge_kind": document.knowledge_kind,
                "proposed_document_type": KNOWLEDGE_KIND_TO_DOCUMENT_TYPE[document.knowledge_kind],
                "entity": document.entity,
                "metadata": {
                    "tags": list(document.tags),
                    "suggested_dependencies": list(document.suggested_dependencies),
                },
                "normalized_content": document.content,
                # The temporary model key is not a formal document key.  The
                # server ID is a safe provisional intention until the Planner
                # resolves the user's final key/version choice.
                "document_key_intention": proposal_document_id,
                "version_intention": None,
                "semantic_conflict_advisories": advisories,
                "retrieval_queries": [],
                "included": True,
                "provenance": dict(provenance),
            })
        return {
            "schema_version": KNOWLEDGE_SCHEMA_VERSION,
            "import_id": request.context.import_id,
            "source_upload_id": request.source.upload_id,
            "source_upload_sha256": request.source.upload_sha256,
            "provenance": provenance,
            "documents": documents,
        }


class KnowledgeProposalExecutor:
    """Run one Knowledge semantic model call and adapt its strict result."""

    def __init__(
        self,
        client: Any,
        *,
        timeout_seconds: float = 240.0,
        max_source_bytes: int = DEFAULT_MAX_PROPOSAL_SOURCE_BYTES,
    ) -> None:
        self.client = client
        self.timeout_seconds = timeout_seconds
        self.max_source_bytes = max_source_bytes
        self.adapter = KnowledgeProposalAdapter()

    @staticmethod
    def _prompt(request: KnowledgeProposalRequest, source_size_bytes: int) -> str:
        allowed = ", ".join(request.allowed_kinds)
        scope = request.context.scope_kind
        return (
            "Produce Knowledge semantic suggestions from the source below.\n"
            "Return JSON matching the supplied internal schema exactly.\n"
            "Only these server-authorized knowledge_kind values may be used: "
            f"{allowed}.\n"
            "Do not emit proposal identity, document keys, versions, supersedes, "
            "dependency legality, destinations, transactions, indexes, or publication decisions.\n"
            f"Target scope: {scope}. Source UTF-8 bytes: {source_size_bytes}.\n"
            "SOURCE START\n"
            f"{request.source.text}\n"
            "SOURCE END"
        )

    def execute(
        self,
        request: KnowledgeProposalRequest,
    ) -> dict[str, Any]:
        if not isinstance(request, KnowledgeProposalRequest):
            raise TypeError("request must be KnowledgeProposalRequest")
        source_size_bytes = validate_source_size(
            request.source,
            max_bytes=self.max_source_bytes,
            call_id=request.context.call_id,
        )
        authoritative = allowed_knowledge_kinds(
            request.context.scope_kind,
            request.capabilities,
        )
        allowed = frozenset(request.allowed_kinds)
        if not allowed:
            raise _failure(
                "KNOWLEDGE_ALLOWED_KINDS_REQUIRED",
                "Server must provide at least one allowed Knowledge kind.",
                call_id=request.context.call_id,
            )
        if not allowed.issubset(authoritative):
            raise _failure(
                "KNOWLEDGE_ALLOWED_KINDS_INVALID",
                "Server-provided Knowledge kinds exceed the scope authority.",
                call_id=request.context.call_id,
            )
        response_schema = copy.deepcopy(KNOWLEDGE_SEMANTIC_SCHEMA)
        response_schema["properties"]["documents"]["items"]["properties"]["knowledge_kind"]["enum"] = sorted(allowed)
        response = self.client.complete(
            prompt=self._prompt(request, source_size_bytes),
            response_schema=response_schema,
            logical_profile=request.context.logical_model_profile,
            timeout_seconds=self.timeout_seconds,
            call_id=request.context.call_id,
            metadata={
                "import_id": request.context.import_id,
                "scope_kind": request.context.scope_kind,
            },
        )
        result = parse_knowledge_semantic_result(response.content, call_id=request.context.call_id)
        # Validate again after strict parsing: parser knows the global shape;
        # the server request owns the scope-specific allowed subset.
        if any(document.knowledge_kind not in allowed for document in result.documents):
            raise _failure(
                "KNOWLEDGE_KIND_NOT_ALLOWED",
                "Semantic output contains a Knowledge kind not allowed by the server.",
                call_id=request.context.call_id,
            )
        return self.adapter.adapt(
            result,
            request,
            source_size_bytes=source_size_bytes,
        )


__all__ = [
    "KNOWLEDGE_SEMANTIC_SCHEMA",
    "KnowledgeProposalAdapter",
    "KnowledgeProposalExecutor",
    "KnowledgeProposalRequest",
    "allowed_knowledge_kinds",
]
