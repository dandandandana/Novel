from __future__ import annotations

from pathlib import Path
from typing import Iterable

from novel_rag.knowledge.contracts import KnowledgeScope
from novel_rag.knowledge.scope import resolve_scope

from .contracts import LogicalScopeRequest


class ScopeGuard:
    def __init__(self, library_root: Path, *, capabilities: Iterable[str] = ()) -> None:
        self.library_root = library_root
        self.capabilities = frozenset(capabilities)

    def resolve(self, request: LogicalScopeRequest) -> KnowledgeScope:
        return resolve_scope(
            self.library_root,
            kind=request.kind,
            story_id=request.story_id,
            timeline_id=request.timeline_id,
            capabilities=self.capabilities,
        )

