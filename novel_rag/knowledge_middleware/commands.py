from __future__ import annotations

from typing import Any, Mapping, Sequence

from novel_rag.knowledge import KnowledgeScope, KnowledgeService


class KnowledgeCommands:
    def __init__(self, service: KnowledgeService) -> None:
        self.service = service

    def create_upload(self, **request: Any) -> dict[str, Any]:
        return self.service.create_upload(**request)

    def analyze_import(
        self, import_id: str, *, command_id: str, scope: KnowledgeScope,
        expected_snapshot_token: str | None = None,
    ) -> dict[str, Any]:
        return self.service.analyze_import(
            import_id, command_id=command_id, scope=scope,
            expected_snapshot_token=expected_snapshot_token,
        )

    def retry_analysis(
        self, import_id: str, *, command_id: str, scope: KnowledgeScope,
        expected_snapshot_token: str | None = None,
    ) -> dict[str, Any]:
        return self.service.retry_analysis(
            import_id, command_id=command_id, scope=scope,
            expected_snapshot_token=expected_snapshot_token,
        )

    def update_proposal(
        self,
        import_id: str,
        proposal: Mapping[str, Any],
        *,
        command_id: str,
        scope: KnowledgeScope,
        expected_snapshot_token: str | None = None,
    ) -> dict[str, Any]:
        return self.service.update_proposal(
            import_id,
            proposal,
            command_id=command_id,
            scope=scope,
            expected_snapshot_token=expected_snapshot_token,
        )

    def split_proposal_document(
        self,
        import_id: str,
        *,
        proposal_document_id: str,
        split_offset: int,
        command_id: str,
        scope: KnowledgeScope,
        expected_snapshot_token: str,
    ) -> dict[str, Any]:
        return self.service.split_proposal_document(
            import_id,
            proposal_document_id=proposal_document_id,
            split_offset=split_offset,
            command_id=command_id,
            scope=scope,
            expected_snapshot_token=expected_snapshot_token,
        )

    def repair_structural_conflicts(
        self, import_id: str, *, command_id: str, scope: KnowledgeScope,
        expected_snapshot_token: str | None = None,
    ) -> dict[str, Any]:
        return self.service.repair_structural_conflicts(
            import_id, command_id=command_id, scope=scope,
            expected_snapshot_token=expected_snapshot_token,
        )

    def validate_proposal(self, import_id: str, *, command_id: str, scope: KnowledgeScope) -> dict[str, Any]:
        return self.service.validate_proposal(import_id, command_id=command_id, scope=scope)

    def approve_knowledge_publish(
        self, import_id: str, *, command_id: str, scope: KnowledgeScope,
        expected_snapshot_token: str, approved_plan_sha256: str,
        documents: Sequence[Mapping[str, str]],
    ) -> dict[str, Any]:
        return self.service.approve_knowledge_publish(
            import_id, command_id=command_id, scope=scope,
            expected_snapshot_token=expected_snapshot_token,
            approved_plan_sha256=approved_plan_sha256, documents=documents,
        )

    def confirm_reference_import(self, import_id: str, **kwargs: Any) -> dict[str, Any]:
        return self.service.confirm_reference_import(import_id, **kwargs)

    def cancel_import(self, import_id: str, *, command_id: str, scope: KnowledgeScope) -> dict[str, Any]:
        return self.service.cancel_import(import_id, command_id=command_id, scope=scope)
