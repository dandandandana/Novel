from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from ..layout import knowledge_runtime_root
from ..upload_intake import MAX_UPLOAD_BYTES, SUPPORTED_MEDIA_TYPES
from .contracts import KnowledgeScope
from .errors import KnowledgeError


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def import_root(library_root: Path, scope: KnowledgeScope, import_id: str) -> Path:
    """Knowledge lifecycle root; raw file quarantine is owned by Shared Upload Intake."""
    if not import_id or any(part in import_id for part in ("/", "\\", "..")):
        raise KnowledgeError("KNOWLEDGE_IMPORT_INVALID", "import_id contains unsafe path fragments")
    base = knowledge_runtime_root(
        library_root,
        story_id=scope.story_id if scope.kind == "story" else None,
        shared=scope.kind == "shared",
    )
    return base / import_id


__all__ = ["MAX_UPLOAD_BYTES", "SUPPORTED_MEDIA_TYPES", "import_root", "utc_now"]
