from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any, Mapping


OUTLINE_IMPORT_SCHEMA_VERSION = "outline-import-v0.1"


class OutlineImportState(str, Enum):
    STAGED = "STAGED"
    ANALYZING = "ANALYZING"
    ANALYSIS_FAILED = "ANALYSIS_FAILED"
    PROPOSAL_READY = "PROPOSAL_READY"
    FORMAL_STALE = "FORMAL_STALE"
    VALIDATING = "VALIDATING"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    READY_FOR_CONFIRMATION = "READY_FOR_CONFIRMATION"
    IMPORTING = "IMPORTING"
    IMPORT_FAILED = "IMPORT_FAILED"
    VERIFYING = "VERIFYING"
    VERIFIED = "VERIFIED"
    CANCELLED = "CANCELLED"


TERMINAL_STATES = {OutlineImportState.VERIFIED, OutlineImportState.CANCELLED}


@dataclass(frozen=True)
class OutlineScope:
    kind: str
    story_id: str
    timeline_id: str

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


class OutlineMiddlewareError(RuntimeError):
    def __init__(self, code: str, message: str, *, details: Mapping[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.details = dict(details or {})

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": str(self), "details": self.details}


def stable_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def sha256_value(value: Any) -> str:
    return hashlib.sha256(stable_json(value).encode("utf-8")).hexdigest()


def snapshot_token(snapshot: Mapping[str, Any]) -> str:
    return sha256_value({
        key: snapshot.get(key)
        for key in (
            "import_id", "state", "source_kind", "formal_outline_snapshot_token",
            "source_upload_id", "source_upload_sha256", "proposal_sha256",
            "validation_sha256", "plan_sha256", "preview_sha256", "verification_sha256",
            "active_call_id", "analysis_deadline_at",
        )
    })
