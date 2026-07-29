from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any, Mapping


KNOWLEDGE_SCHEMA_VERSION = "knowledge-import-v0.1"
SHARED_IMPORT_CAPABILITY = "knowledge:shared:publish"


class KnowledgeState(str, Enum):
    STAGED = "STAGED"
    ANALYZING = "ANALYZING"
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
            "import_id", "state", "proposal_sha256", "validation_sha256",
            "plan_sha256", "approval_sha256", "transaction_id",
            "verification_sha256",
        )
    }
    return sha256_value(material)

