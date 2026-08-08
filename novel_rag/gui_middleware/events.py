from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Mapping


class EventBridge:
    """Snapshot observer. Notifications are never a Runtime truth source."""

    def __init__(self) -> None:
        self._sequence: dict[str, int] = {}

    def observe(self, previous: Mapping[str, Any] | None, current: Mapping[str, Any], *, event_source: str = "middleware_observer") -> dict[str, Any] | None:
        if previous and previous.get("snapshot_token") == current.get("snapshot_token"):
            return None
        task_id = str(current.get("task_id") or "")
        sequence = self._sequence.get(task_id, 0) + 1
        self._sequence[task_id] = sequence
        changed = sorted(
            key for key in set(previous or {}) | set(current)
            if (previous or {}).get(key) != current.get(key)
        )
        material = {"task_id": task_id, "sequence": sequence, "snapshot_token": current.get("snapshot_token"), "source": event_source}
        return {
            "schema_version": "gui-event-v1.0",
            "event_id": hashlib.sha256(json.dumps(material, sort_keys=True).encode("utf-8")).hexdigest(),
            "sequence": sequence,
            "story_id": current.get("identity", {}).get("story_id"),
            "timeline_id": current.get("identity", {}).get("timeline_id"),
            "task_id": task_id,
            "event_type": "snapshot_changed",
            "event_source": event_source if event_source in {"runtime", "middleware_observer"} else "middleware_observer",
            "occurred_at": datetime.now(timezone.utc).isoformat(),
            "snapshot_token": current.get("snapshot_token"),
            "changed_fields": changed,
        }

    @staticmethod
    def client_action(*, last_sequence: int | None, event: Mapping[str, Any], known_event_ids: set[str]) -> str:
        if str(event.get("event_id")) in known_event_ids:
            return "ignore_duplicate"
        sequence = int(event.get("sequence", 0))
        if last_sequence is None or sequence != last_sequence + 1:
            return "refetch_snapshot"
        return "accept_notification"

