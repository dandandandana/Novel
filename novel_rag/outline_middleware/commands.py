from __future__ import annotations

from typing import Any, Mapping, Sequence


class OutlineCommands:
    def __init__(self, service: Any) -> None:
        self.service = service

    def create_outline_upload(self, **request: Any) -> dict[str, Any]:
        return self.service.create_outline_upload(**request)

    def create_outline_edit_proposal(self, **request: Any) -> dict[str, Any]:
        return self.service.create_outline_edit_proposal(**request)

    def analyze_outline_import(self, import_id: str, **request: Any) -> dict[str, Any]:
        return self.service.analyze_outline_import(import_id, **request)

    def retry_analysis(self, import_id: str, **request: Any) -> dict[str, Any]:
        return self.service.retry_analysis(import_id, **request)

    def update_outline_proposal(
        self,
        import_id: str,
        proposal: Mapping[str, Any],
        *,
        expected_snapshot_token: str | None = None,
        **request: Any,
    ) -> dict[str, Any]:
        return self.service.update_outline_proposal(
            import_id,
            proposal,
            expected_snapshot_token=expected_snapshot_token,
            **request,
        )

    def validate_outline_proposal(self, import_id: str, **request: Any) -> dict[str, Any]:
        return self.service.validate_outline_proposal(import_id, **request)

    def confirm_outline_import(
        self,
        import_id: str,
        *,
        documents: Sequence[Mapping[str, str]],
        **request: Any,
    ) -> dict[str, Any]:
        return self.service.confirm_outline_import(import_id, documents=documents, **request)

    def cancel_outline_import(self, import_id: str, **request: Any) -> dict[str, Any]:
        return self.service.cancel_outline_import(import_id, **request)
