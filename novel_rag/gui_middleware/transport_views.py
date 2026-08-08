from __future__ import annotations

import dataclasses
from typing import Any

from .schema_tools import dataclass_json_schema
from .wire_contracts import (
    JsonValue,
    KnowledgeKind,
    KnowledgeVersionIntention,
    OutlineContent,
    OutlineCoordinateIntention,
    OutlineLevel,
    OutlineOperationIntention,
    OutlineVersionIntention,
)


@dataclasses.dataclass(frozen=True)
class CommandReceiptView:
    command_receipt: dict[str, Any]
    deduplicated: bool


@dataclasses.dataclass(frozen=True)
class ProjectInitializationTransportView:
    schema_version: str
    initialization_id: str
    command_id: str
    story_id: str
    timeline_id: str
    title: str
    description: str
    state: str
    current_step: str
    failure: dict[str, Any] | None
    verification: dict[str, bool]
    capabilities: dict[str, bool]
    retry_allowed: bool
    user_message: str


@dataclasses.dataclass(frozen=True)
class ImportActionView:
    command: str
    label: str
    description: str
    danger_level: str
    enabled: bool


@dataclasses.dataclass(frozen=True)
class FormalOutlineDocumentView:
    document_id: str
    document_key: str
    level: str
    outline_id: str | None
    title: str
    version: str
    status: str
    updated_at: str | None
    coordinate: dict[str, int]
    content: dict[str, Any]
    document_sha256: str


@dataclasses.dataclass(frozen=True)
class FormalOutlineChapterBranchView:
    document: FormalOutlineDocumentView
    scenes: list[FormalOutlineDocumentView]


@dataclasses.dataclass(frozen=True)
class FormalOutlineVolumeBranchView:
    document: FormalOutlineDocumentView
    chapters: list[FormalOutlineChapterBranchView]


@dataclasses.dataclass(frozen=True)
class FormalOutlineHierarchyView:
    series: list[FormalOutlineDocumentView]
    volumes: list[FormalOutlineVolumeBranchView]
    orphan_chapters: list[FormalOutlineChapterBranchView]
    orphan_scenes: list[FormalOutlineDocumentView]


@dataclasses.dataclass(frozen=True)
class FormalOutlineReadView:
    schema_version: str
    target_scope: dict[str, Any]
    outline_snapshot_token: str
    hierarchy: FormalOutlineHierarchyView
    document_count: int
    actions: list[ImportActionView]


@dataclasses.dataclass(frozen=True)
class OutlineEditableProposalDocumentView:
    proposal_document_id: str
    title: str
    level: OutlineLevel
    outline_id: str | None
    coordinate_intention: OutlineCoordinateIntention
    content: OutlineContent
    operation_intention: OutlineOperationIntention
    version_intention: OutlineVersionIntention | None
    included: bool


@dataclasses.dataclass(frozen=True)
class OutlineEditableProposalView:
    schema_version: str
    import_id: str
    source_upload_id: str
    source_upload_sha256: str
    documents: list[OutlineEditableProposalDocumentView]


@dataclasses.dataclass(frozen=True)
class OutlineImportSnapshotView:
    schema_version: str
    import_id: str
    target_scope: dict[str, Any]
    state: str
    source_kind: str
    formal_outline_snapshot_token: str | None
    source_upload_id: str
    source_upload_sha256: str
    proposal_sha256: str | None
    validation_sha256: str | None
    plan_sha256: str | None
    preview_sha256: str | None
    verification_sha256: str | None
    snapshot_token: str
    created_at: str
    updated_at: str
    last_error: dict[str, Any] | None
    production_effect: str
    actions: list[ImportActionView]
    analysis_available: bool | None = None
    analysis_unavailable_reason: str | None = None


@dataclasses.dataclass(frozen=True)
class KnowledgeImportSnapshotView:
    schema_version: str
    import_id: str
    scope: dict[str, Any]
    state: str
    state_label: str
    state_description: str
    source_upload_sha256: str
    proposal_sha256: str | None
    validation_sha256: str | None
    plan_sha256: str | None
    preview_sha256: str | None
    approval_sha256: str | None
    transaction_id: str | None
    verification_sha256: str | None
    snapshot_token: str
    production_effect: str
    created_at: str
    updated_at: str
    last_error: dict[str, Any] | None
    cleanup_eligible: bool
    actions: list[ImportActionView]
    analysis_available: bool | None = None
    analysis_unavailable_reason: str | None = None


@dataclasses.dataclass(frozen=True)
class KnowledgeKindOptionView:
    knowledge_kind: str
    document_type: str
    label: str


@dataclasses.dataclass(frozen=True)
class KnowledgeProposalDocumentView:
    proposal_document_id: str
    title: str
    knowledge_kind: KnowledgeKind
    proposed_document_type: str | None
    entity: str | None
    metadata: dict[str, JsonValue]
    normalized_content: JsonValue
    document_key_intention: str
    version_intention: KnowledgeVersionIntention | None
    semantic_conflict_advisories: list[JsonValue]
    retrieval_queries: list[str]
    included: bool


@dataclasses.dataclass(frozen=True)
class KnowledgeImportProposalView:
    schema_version: str
    import_id: str
    source_upload_sha256: str
    knowledge_kind_options: list[KnowledgeKindOptionView]
    documents: list[KnowledgeProposalDocumentView]


@dataclasses.dataclass(frozen=True)
class KnowledgeEditableProposalDocumentView:
    proposal_document_id: str
    title: str
    knowledge_kind: KnowledgeKind
    proposed_document_type: str | None
    entity: str | None
    metadata: dict[str, JsonValue]
    normalized_content: JsonValue
    document_key_intention: str
    version_intention: KnowledgeVersionIntention | None
    semantic_conflict_advisories: list[JsonValue]
    retrieval_queries: list[str]
    included: bool


@dataclasses.dataclass(frozen=True)
class KnowledgeEditableProposalView:
    schema_version: str
    import_id: str
    source_upload_sha256: str
    knowledge_kind_options: list[KnowledgeKindOptionView]
    documents: list[KnowledgeEditableProposalDocumentView]


@dataclasses.dataclass(frozen=True)
class KnowledgeValidationErrorView:
    code: str
    field: str
    message: str


@dataclasses.dataclass(frozen=True)
class KnowledgeImportValidationView:
    schema_version: str
    status: str
    errors: list[KnowledgeValidationErrorView]
    included_documents: int
    validation_sha256: str


@dataclasses.dataclass(frozen=True)
class KnowledgePreviewDocumentView:
    proposal_document_id: str
    normalized_document_sha256: str
    title: str
    document_type: str
    resolved_document_key: str
    current_version: str | None
    proposed_version: str
    resolved_supersedes: str | None
    duplicate_status: str
    duplicate_label: str
    semantic_conflict_advisories: list[Any]
    retrieval_queries: list[str]
    validation_status: str
    structural_conflicts: list[Any]
    diff: list[str]
    index_effect: str
    index_effect_label: str


@dataclasses.dataclass(frozen=True)
class KnowledgeImportPreviewView:
    schema_version: str
    import_id: str
    target_scope: dict[str, Any]
    source_upload_sha256: str
    import_plan_sha256: str
    preview_sha256: str
    documents: list[KnowledgePreviewDocumentView]
    structural_conflicts: list[Any]
    approval_required: bool


@dataclasses.dataclass(frozen=True)
class KnowledgeImportVerificationView:
    schema_version: str
    target_scope: dict[str, Any]
    document_indexed: bool
    missing_documents: list[str]
    chunk_count: int
    positive_queries: list[dict[str, Any]]
    isolation_queries: list[dict[str, Any]]
    deprecated_retrieved: int
    draft_retrieved: int
    cross_story_leaks: int
    runtime_artifact_indexed: int
    unapproved_proposal_indexed: int
    quarantine_upload_indexed: int
    status: str
    verification_sha256: str


@dataclasses.dataclass(frozen=True)
class KnowledgeDocumentSummaryView:
    document_id: str
    title: str
    type: str
    entity: str | None
    status: str | None
    version: str | None
    updated_at: str | None
    searchable: bool
    canon_authority: bool
    source: str
    scope: dict[str, Any]
    supersedes: list[str]
    supersedes: list[str]


@dataclasses.dataclass(frozen=True)
class KnowledgeLibraryView:
    documents: list[KnowledgeDocumentSummaryView]


@dataclasses.dataclass(frozen=True)
class KnowledgeRetrievalEvidenceView:
    document_id: str
    title: str
    document_type: str
    status: str
    score: float
    content: str


@dataclasses.dataclass(frozen=True)
class KnowledgeRetrievalTestView:
    query: str
    scope: dict[str, Any]
    matched_count: int
    results: list[KnowledgeRetrievalEvidenceView]


@dataclasses.dataclass(frozen=True)
class KnowledgeDocumentDetailView(KnowledgeDocumentSummaryView):
    content: str
    version_history: list[KnowledgeDocumentSummaryView]
    retrieval_evidence: dict[str, Any]
    version_history: list[KnowledgeDocumentSummaryView]
    retrieval_evidence: dict[str, Any]


@dataclasses.dataclass(frozen=True)
class ContentView:
    schema_version: str
    task_id: str
    artifact_id: str
    artifact_type: str
    sha256: str
    content: str


@dataclasses.dataclass(frozen=True)
class EditorWorkspaceView:
    schema_version: str
    story_id: str
    timeline_id: str
    task_id: str
    base_artifact_id: str
    base_sha256: str
    workspace_revision: int
    editor_content: str
    updated_at: str
    stale_base: bool
    submitted: bool
    submission_receipt: dict[str, Any] | None
    runtime_artifact: bool
    audited: bool
    approved: bool
    indexed: bool
    production_effect: bool


@dataclasses.dataclass(frozen=True)
class EditorWorkspaceEnvelopeView:
    workspace: EditorWorkspaceView | None


@dataclasses.dataclass(frozen=True)
class EventPollView:
    snapshot_token: str
    event: dict[str, Any] | None


TRANSPORT_VIEW_TYPES = (
    CommandReceiptView,
    ProjectInitializationTransportView,
    ImportActionView,
    FormalOutlineDocumentView,
    FormalOutlineChapterBranchView,
    FormalOutlineVolumeBranchView,
    FormalOutlineHierarchyView,
    FormalOutlineReadView,
    OutlineEditableProposalDocumentView,
    OutlineEditableProposalView,
    OutlineImportSnapshotView,
    KnowledgeImportSnapshotView,
    KnowledgeKindOptionView,
    KnowledgeProposalDocumentView,
    KnowledgeImportProposalView,
    KnowledgeEditableProposalDocumentView,
    KnowledgeEditableProposalView,
    KnowledgeValidationErrorView,
    KnowledgeImportValidationView,
    KnowledgePreviewDocumentView,
    KnowledgeImportPreviewView,
    KnowledgeImportVerificationView,
    KnowledgeDocumentSummaryView,
    KnowledgeLibraryView,
    KnowledgeRetrievalEvidenceView,
    KnowledgeRetrievalTestView,
    KnowledgeDocumentDetailView,
    ContentView,
    EditorWorkspaceView,
    EditorWorkspaceEnvelopeView,
    EventPollView,
)


def export_transport_view_schemas() -> dict[str, Any]:
    return {
        contract.__name__: {
            **dataclass_json_schema(contract, require_all=True),
            "x-contract-kind": "response",
        }
        for contract in TRANSPORT_VIEW_TYPES
    }
