from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from novel_rag.documents import iter_shared_documents, iter_story_documents, load_document
from novel_rag.index import SqliteIndex
from novel_rag.knowledge import KnowledgeError, KnowledgeScope, KnowledgeService
from novel_rag.layout import knowledge_runtime_root, shared_index_path, story_index_path

from .presentation import (
    present_library_document,
    present_preview,
    present_proposal,
    present_snapshot,
    present_validation,
    present_verification,
)


class KnowledgeQueries:
    def __init__(self, service: KnowledgeService) -> None:
        self.service = service

    def get_import_snapshot(self, import_id: str, scope: KnowledgeScope, *, developer: bool = False) -> dict[str, Any]:
        return present_snapshot(self.service.get_import_snapshot(import_id, scope=scope), developer=developer)

    def get_import_proposal(self, import_id: str, scope: KnowledgeScope) -> dict[str, Any]:
        return present_proposal(self.service.get_artifact(import_id, "proposal", scope=scope))

    def get_import_validation(self, import_id: str, scope: KnowledgeScope) -> dict[str, Any]:
        return present_validation(self.service.get_artifact(import_id, "validation", scope=scope))

    def get_import_preview(self, import_id: str, scope: KnowledgeScope) -> dict[str, Any]:
        return present_preview(self.service.get_artifact(import_id, "preview", scope=scope))

    def get_publish_result(self, import_id: str, scope: KnowledgeScope) -> dict[str, Any]:
        return present_verification(self.service.get_artifact(import_id, "verification", scope=scope))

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
        documents = []
        for path in paths:
            document = load_document(path)
            if str(document.metadata.get("timeline_id")) == scope.timeline_id:
                documents.append(document)
        selected = next((document for document in documents if document.document_id == document_id), None)
        if selected is not None:
            result = present_library_document(selected.metadata, source=str(selected.metadata.get("source", "repository")))
            result["content"] = self._present_content(selected.body)
            document_key = selected.metadata.get("document_key")
            history = [
                document for document in documents
                if document_key and document.metadata.get("document_key") == document_key
            ] or [selected]
            result["version_history"] = [
                present_library_document(document.metadata, source=str(document.metadata.get("source", "repository")))
                for document in sorted(history, key=lambda item: str(item.metadata.get("version", "")), reverse=True)
            ]
            result["retrieval_evidence"] = self._retrieval_evidence(scope, selected.document_id)
            if developer:
                result["diagnostics"] = {"source_file": str(selected.path), "metadata": selected.metadata}
            return result
        raise KeyError(document_id)

    def test_retrieval(self, query: str, scope: KnowledgeScope, *, limit: int = 6) -> dict[str, Any]:
        """Run one read-only, scope-bound query against the existing index."""
        normalized = str(query or "").strip()
        if not normalized:
            raise KnowledgeError("KNOWLEDGE_QUERY_REQUIRED", "retrieval query must not be empty")
        index_path = (
            shared_index_path(self.service.index_root)
            if scope.kind == "shared"
            else story_index_path(self.service.index_root, scope.story_id)
        )
        if not index_path.is_file():
            raise KnowledgeError("KNOWLEDGE_INDEX_UNAVAILABLE", "scope index is not available")
        results = SqliteIndex(index_path).search(
            normalized,
            scope.story_id,
            scope.timeline_id,
            limit=max(1, min(int(limit), 20)),
        )
        evidence = []
        for result in results:
            # SqliteIndex already applies these predicates; retain the check at this
            # boundary so a malformed index cannot leak another logical scope.
            metadata = result.metadata
            if (
                str(metadata.get("story_id")) != scope.story_id
                or str(metadata.get("timeline_id")) != scope.timeline_id
            ):
                continue
            evidence.append({
                "document_id": result.document_id,
                "title": result.title,
                "document_type": result.document_type,
                "status": result.status,
                "score": result.score,
                "content": result.content,
            })
        return {
            "query": normalized,
            "scope": scope.as_dict(),
            "matched_count": len(evidence),
            "results": evidence,
        }

    @staticmethod
    def _present_content(body: Any) -> str:
        if isinstance(body, dict) and set(body) == {"knowledge"}:
            knowledge = body.get("knowledge")
            if isinstance(knowledge, dict) and set(knowledge) == {"content"} and isinstance(knowledge.get("content"), str):
                return knowledge["content"]
        return yaml.safe_dump(body, allow_unicode=True, sort_keys=False).strip()

    def _retrieval_evidence(self, scope: KnowledgeScope, document_id: str) -> dict[str, Any]:
        index_path = shared_index_path(self.service.index_root) if scope.kind == "shared" else story_index_path(self.service.index_root, scope.story_id)
        if not index_path.is_file():
            return {"indexed": False, "scope_verified": False, "searchable": False, "status": None}
        connection = SqliteIndex(index_path).connect_readonly()
        try:
            row = connection.execute(
                "SELECT story_id, timeline_id, status FROM documents WHERE document_id = ?",
                (document_id,),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            return {"indexed": False, "scope_verified": False, "searchable": False, "status": None}
        scope_verified = str(row["story_id"]) == scope.story_id and str(row["timeline_id"]) == scope.timeline_id
        status = str(row["status"])
        return {
            "indexed": True,
            "scope_verified": scope_verified,
            "searchable": scope_verified and status in {"active", "canon"},
            "status": status,
        }
