from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from .contracts import KNOWLEDGE_SCHEMA_VERSION, sha256_value, snapshot_token


def build_lifecycle_event(snapshot: Mapping[str, Any], previous_state: str | None) -> dict[str, Any]:
    material = {
        "import_id": snapshot.get("import_id"),
        "previous_state": previous_state,
        "state": snapshot.get("state"),
        "snapshot_token": snapshot_token(snapshot),
    }
    return {
        "schema_version": KNOWLEDGE_SCHEMA_VERSION,
        "event_id": "ke-" + sha256_value(material)[:24],
        "event_type": "knowledge.lifecycle.changed",
        **material,
        "occurred_at": datetime.now(timezone.utc).isoformat(),
    }

