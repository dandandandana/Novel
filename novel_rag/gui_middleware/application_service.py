from __future__ import annotations

from pathlib import Path
from typing import Any

from .commands import GuiCommandGateway
from .contracts import export_json_schemas
from .diagnostics import DeveloperDiagnostics
from .events import EventBridge
from .presentation import present_error
from .queries import GuiQueryService


class GuiApplicationService:
    """Transport-neutral facade. It translates user intent, never lifecycle state."""

    def __init__(
        self,
        library_root: Path,
        runtime_service: Any,
        *,
        developer_mode: bool = False,
        summary_root: Path | None = None,
        receipt_root: Path | None = None,
    ) -> None:
        self.queries = GuiQueryService(library_root, runtime_service, summary_root=summary_root, developer_mode=developer_mode)
        self.commands = GuiCommandGateway(library_root, runtime_service, receipt_root=receipt_root)
        self.diagnostics = DeveloperDiagnostics(library_root, enabled=developer_mode)
        self.events = EventBridge()

    @staticmethod
    def schemas() -> dict[str, Any]:
        return export_json_schemas()

    @staticmethod
    def present_error(error: Exception, **scope: Any) -> dict[str, Any]:
        return present_error(error, **scope)

