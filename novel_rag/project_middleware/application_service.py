from __future__ import annotations

from pathlib import Path

from ..project_lifecycle import ProjectLifecycleService
from .commands import ProjectCommandGateway
from .diagnostics import ProjectDiagnostics
from .queries import ProjectQueryService


class ProjectApplicationService:
    """Thin transport-neutral adapter; ProjectLifecycleService owns all transitions."""

    def __init__(self, library_root: Path, *, index_directory: Path | None = None, receipt_root: Path | None = None) -> None:
        project_receipts = receipt_root / "project-initializations" if receipt_root is not None else None
        self.lifecycle = ProjectLifecycleService(library_root, index_directory=index_directory, receipt_root=project_receipts)
        self.commands = ProjectCommandGateway(self.lifecycle)
        self.queries = ProjectQueryService(self.lifecycle)
        self.diagnostics = ProjectDiagnostics(self.lifecycle.store)
