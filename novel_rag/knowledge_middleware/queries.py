from __future__ import annotations

from pathlib import Path
from typing import Any

from novel_rag.documents import iter_shared_documents, iter_story_documents, load_document
from novel_rag.knowledge import KnowledgeScope, KnowledgeService
from novel_rag.layout import knowledge_runtime_root

from .presentation import present_library_document, present_snapshot


class KnowledgeQueries:
    def __init__(self, service: KnowledgeService) -> None:
        self.service = service

    def get_import_snapshot(self, import_id: str, scope: KnowledgeScope, *, developer: bool = False) -> dict[str, Any]:
        return present_snapshot(self.service.get_import_snapshot(import_id, scope=scope), developer=developer)

    def get_import_proposal(self, import_id: str, scope: KnowledgeScope) -> dict[str, Any]:
        return self.service.get_artifact(import_id, "proposal", scope=scope)

    def get_import_preview(self, import_id: str, scope: KnowledgeScope) -> dict[str, Any]:
        return self.service.get_artifact(import_id, "preview", scope=scope)

    def get_publish_result(self, import_id: str, scope: KnowledgeScope) -> dict[str, Any]:
        return self.service.get_artifact(import_id, "verification", scope=scope)

    def list_imports(self, scope: KnowledgeScope, *, developer: bool = False) -> list[dict[str, Any]]:
        base = knowledge_runtime_root(
            self.service.library_root,
            story_id=scope.story_id if scope.kind == "story" else None,
            shared=scope.kind == "shared",
        )
        results = []
        for path in sorted(base.glob("*/snapshot.yaml")) if base.exists() else []:
            import_id = path.parent.name
            results.append(self.get_import_snapshot(import_id, scope, developer=developer))
        return results

    def get_document_library(self, scope: KnowledgeScope) -> list[dict[str, Any]]:
        paths = iter_shared_documents(self.service.library_root) if scope.kind == "shared" else iter_story_documents(self.service.library_root, scope.story_id)
        results = []
        for path in paths:
            document = load_document(path)
            if str(document.metadata.get("timeline_id")) != scope.timeline_id:
                continue
            results.append(present_library_document(document.metadata, source=str(document.metadata.get("source", "repository"))))
        return results

    def get_document_detail(self, scope: KnowledgeScope, document_id: str, *, developer: bool = False) -> dict[str, Any]:
        paths = iter_shared_documents(self.service.library_root) if scope.kind == "shared" else iter_story_documents(self.service.library_root, scope.story_id)
        for path in paths:
            document = load_document(path)
            if document.document_id != document_id or str(document.metadata.get("timeline_id")) != scope.timeline_id:
                continue
            result = present_library_document(document.metadata, source=str(document.metadata.get("source", "repository")))
            result["content"] = document.body
            if developer:
                result["diagnostics"] = {"source_file": str(path), "metadata": document.metadata}
            return result
        raise KeyError(document_id)
