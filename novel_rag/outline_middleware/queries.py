from __future__ import annotations

from typing import Any

from .contracts import OutlineScope


class OutlineQueries:
    def __init__(self, service: Any) -> None:
        self.service = service

    def get_outline_import_snapshot(self, import_id: str, scope: OutlineScope) -> dict[str, Any]:
        return self.service.get_outline_import_snapshot(import_id, scope)

    def get_formal_outline(self, scope: OutlineScope) -> dict[str, Any]:
        return self.service.get_formal_outline(scope)

    def get_outline_import_proposal(self, import_id: str, scope: OutlineScope) -> dict[str, Any]:
        return self.service.get_outline_import_artifact(import_id, scope, "proposal")

    def get_outline_import_preview(self, import_id: str, scope: OutlineScope) -> dict[str, Any]:
        return self.service.get_outline_import_artifact(import_id, scope, "preview")

    def get_outline_import_result(self, import_id: str, scope: OutlineScope) -> dict[str, Any]:
        return self.service.get_outline_import_artifact(import_id, scope, "verification")
