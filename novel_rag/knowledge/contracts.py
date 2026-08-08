from __future__ import annotations
from ..proposal_shared.contracts import ProposalExecutionContext, ProposalSource

import hashlib
import json
from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any, Iterable, Mapping


KNOWLEDGE_SCHEMA_VERSION = "knowledge-import-v0.1"
SHARED_IMPORT_CAPABILITY = "knowledge:shared:publish"


class KnowledgeState(str, Enum):
    STAGED = "STAGED"
    ANALYZING = "ANALYZING"
    ANALYSIS_FAILED = "ANALYSIS_FAILED"
    PROPOSAL_READY = "PROPOSAL_READY"
    VALIDATING = "VALIDATING"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    READY_FOR_CONFIRMATION = "READY_FOR_CONFIRMATION"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    PUBLISHING = "PUBLISHING"
    PUBLISH_FAILED = "PUBLISH_FAILED"
    VERIFYING = "VERIFYING"
    VERIFICATION_FAILED = "VERIFICATION_FAILED"
    VERIFIED = "VERIFIED"
    CANCELLED = "CANCELLED"


TERMINAL_STATES = {KnowledgeState.VERIFIED, KnowledgeState.CANCELLED}

PUBLISHABLE_TYPES = frozenset({
    "reference", "canon", "rule", "judgment_spec", "generator_spec",
    "audit_spec", "style_sample",
})


@dataclass(frozen=True)
class KnowledgeScope:
    kind: str
    story_id: str
    timeline_id: str

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


KNOWLEDGE_KIND_TO_DOCUMENT_TYPE = {
    "character_reference": "reference",
    "world_reference": "reference",
    "relationship": "reference",
    "canon_change": "canon",
    "outline": "outline",
    "character_state_proposal": "character_state",
    "world_state_proposal": "world_state",
    "writing_rule": "rule",
    "judgment_spec": "judgment_spec",
    "generator_spec": "generator_spec",
    "audit_spec": "audit_spec",
    "style_material": "style_sample",
}


def allowed_knowledge_kinds(
    scope: KnowledgeScope | Mapping[str, Any] | str | None,
    capabilities: Iterable[str] = (),
) -> frozenset[str]:
    """Return the Knowledge-domain kind authority for one import scope."""

    if isinstance(scope, str):
        scope_kind = scope
    elif isinstance(scope, KnowledgeScope):
        scope_kind = scope.kind
    elif isinstance(scope, Mapping):
        value = scope.get("kind") or scope.get("scope_kind")
        scope_kind = str(value) if value is not None else None
    else:
        scope_kind = None

    # Shared-system type authority remains in the repository configuration;
    # publishable Knowledge types are owned by this contract module.
    from ..config import SYSTEM_DOCUMENT_TYPES

    capabilities_set = frozenset(str(value) for value in capabilities)
    publishable = {
        kind
        for kind, document_type in KNOWLEDGE_KIND_TO_DOCUMENT_TYPE.items()
        if document_type in PUBLISHABLE_TYPES
    }
    if scope_kind == "story":
        return frozenset(publishable)
    if scope_kind == "shared":
        if SHARED_IMPORT_CAPABILITY not in capabilities_set:
            return frozenset()
        return frozenset(
            kind
            for kind in publishable
            if KNOWLEDGE_KIND_TO_DOCUMENT_TYPE[kind] in SYSTEM_DOCUMENT_TYPES
        )
    return frozenset()


def stable_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_value(value: Any) -> str:
    return sha256_bytes(stable_json(value).encode("utf-8"))


def snapshot_token(snapshot: Mapping[str, Any]) -> str:
    material = {
        key: snapshot.get(key)
        for key in (
            "import_id", "state", "source_upload_id", "source_upload_sha256",
            "proposal_sha256", "validation_sha256",
            "plan_sha256", "approval_sha256", "transaction_id",
            "verification_sha256", "active_call_id", "analysis_deadline_at",
        )
    }
    return sha256_value(material)


@dataclass(frozen=True)
class KnowledgeProposalRequest:
    """Immutable Knowledge semantic request crossing the Proposal boundary."""

    context: ProposalExecutionContext
    source: ProposalSource
    allowed_kinds: tuple[str, ...]
    capabilities: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.context, ProposalExecutionContext):
            raise TypeError("context must be ProposalExecutionContext")
        if not isinstance(self.source, ProposalSource):
            raise TypeError("source must be ProposalSource")
        if isinstance(self.allowed_kinds, str):
            raise TypeError("allowed_kinds must be an iterable of strings")
        kinds = tuple(self.allowed_kinds)
        if any(not isinstance(kind, str) or not kind.strip() for kind in kinds):
            raise ValueError("allowed_kinds must contain non-empty strings")
        if len(set(kinds)) != len(kinds):
            raise ValueError("allowed_kinds must not contain duplicates")
        capabilities = tuple(self.capabilities)
        if any(not isinstance(value, str) or not value.strip() for value in capabilities):
            raise ValueError("capabilities must contain non-empty strings")
        object.__setattr__(self, "allowed_kinds", kinds)
        object.__setattr__(self, "capabilities", capabilities)


