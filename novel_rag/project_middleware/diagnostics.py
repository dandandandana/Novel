from __future__ import annotations

from typing import Any

from ..project_lifecycle import ProjectInitializationStore


class ProjectDiagnostics:
    """Read-only initialization evidence for the developer drawer."""

    def __init__(self, store: ProjectInitializationStore) -> None:
        self.store = store

    def get(self, initialization_id: str) -> dict[str, Any]:
        receipt = self.store.load(initialization_id)
        return {
            "initialization_id": receipt.get("initialization_id"),
            "request_sha256": receipt.get("request_sha256"),
            "state": receipt.get("state"),
            "current_step": receipt.get("current_step"),
            "events": tuple(receipt.get("events", [])),
            "verification": dict(receipt.get("verification", {})),
            "developer_failure_detail": (receipt.get("failure") or {}).get("developer_detail"),
        }
