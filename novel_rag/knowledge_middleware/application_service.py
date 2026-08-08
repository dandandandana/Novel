from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

from novel_rag.knowledge import KnowledgeService
from novel_rag.upload_intake import UploadIntakeService

from .commands import KnowledgeCommands
from .queries import KnowledgeQueries
from .scope_guard import ScopeGuard


class KnowledgeApplicationService:
    """Composition root; all lifecycle authority remains in KnowledgeService."""

    def __init__(
        self,
        library_root: Path,
        index_root: Path,
        *,
        capabilities: Iterable[str] = (),
        upload_intake: UploadIntakeService | None = None,
        proposal_executor: Any | None = None,
    ) -> None:
        self.core = KnowledgeService(
            library_root, index_root, capabilities=capabilities, upload_intake=upload_intake,
            proposal_executor=proposal_executor,
        )
        self.scope_guard = ScopeGuard(library_root, capabilities=capabilities)
        self.commands = KnowledgeCommands(self.core)
        self.queries = KnowledgeQueries(self.core)
