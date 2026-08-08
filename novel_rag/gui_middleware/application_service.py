from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from ..knowledge_middleware import KnowledgeApplicationService
from ..outline_middleware import OutlineApplicationService, OutlineScope
from ..project_middleware import ProjectApplicationService
from ..proposal_execution.config import (
    PROPOSAL_BACKEND_UNAVAILABLE,
    ProposalProviderConfig,
    build_proposal_executors,
    test_proposal_provider,
)
from ..upload_intake import UploadIntakeService
from .commands import GuiCommandGateway
from .contracts import export_json_schemas
from .diagnostics import DeveloperDiagnostics
from .events import EventBridge
from .editor_workspace import EditorWorkspaceApplicationService, EditorWorkspaceDraftStore
from .presentation import present_error
from .queries import GuiQueryService
from .transport_views import export_transport_view_schemas
from .wire_contracts import export_wire_json_schemas


class GuiApplicationService:
    """Transport-neutral facade. It translates user intent, never lifecycle state."""

    def __init__(
        self,
        library_root: Path,
        runtime_service: Any,
        *,
        workspace_root: Path | None = None,
        developer_mode: bool = False,
        summary_root: Path | None = None,
        receipt_root: Path | None = None,
        index_root: Path | None = None,
        outline_proposal_executor: Any | None = None,
        knowledge_proposal_executor: Any | None = None,
        knowledge_capabilities: tuple[str, ...] = (),
        provider_config: ProposalProviderConfig | None = None,
    ) -> None:
        self._proposal_provider_lock = threading.RLock()
        if outline_proposal_executor is None and knowledge_proposal_executor is None:
            outline_proposal_executor, knowledge_proposal_executor, provider_config = build_proposal_executors(
                provider_config,
            )
        elif provider_config is None:
            provider_config = ProposalProviderConfig.from_env()
        resolved_library = library_root.resolve()
        resolved_index = (index_root or resolved_library / "index").resolve()
        self.uploads = UploadIntakeService(resolved_library)
        self.proposal_provider_config = provider_config
        self.outlines = OutlineApplicationService(
            resolved_library,
            resolved_index,
            workspace_root=workspace_root or resolved_library.parent,
            upload_intake=self.uploads,
            proposal_executor=outline_proposal_executor,
        )
        self.knowledge = KnowledgeApplicationService(
            resolved_library,
            resolved_index,
            capabilities=knowledge_capabilities,
            upload_intake=self.uploads,
            proposal_executor=knowledge_proposal_executor,
        )
        formal_outline_reader = lambda story_id, timeline_id: self.outlines.queries.get_formal_outline(
            OutlineScope("story", story_id, timeline_id)
        )
        self.queries = GuiQueryService(
            library_root,
            runtime_service,
            summary_root=summary_root,
            developer_mode=developer_mode,
            formal_outline_query=formal_outline_reader,
        )
        self.commands = GuiCommandGateway(
            library_root,
            runtime_service,
            receipt_root=receipt_root,
            formal_outline_query=formal_outline_reader,
        )
        self.diagnostics = DeveloperDiagnostics(library_root, enabled=developer_mode)
        self.events = EventBridge()
        self.editor_workspace = EditorWorkspaceApplicationService(
            EditorWorkspaceDraftStore(resolved_library / "workspace" / "editor-drafts"),
            self.queries,
            self.commands,
        )
        self.projects = ProjectApplicationService(library_root, receipt_root=receipt_root)

    @staticmethod
    def schemas() -> dict[str, Any]:
        return {
            **export_json_schemas(),
            **export_transport_view_schemas(),
            **export_wire_json_schemas(),
        }

    @staticmethod
    def present_error(error: Exception, **scope: Any) -> dict[str, Any]:
        return present_error(error, **scope)

    def proposal_provider_status(self) -> dict[str, Any]:
        """Return only provider metadata safe for the local GUI."""

        with self._proposal_provider_lock:
            return self.proposal_provider_config.readiness()

    @staticmethod
    def _gui_provider_config(
        *,
        api_key: str | None,
        model: str,
        timeout_seconds: int | float,
        base_url: str | None = None,
    ) -> ProposalProviderConfig:
        return ProposalProviderConfig.for_gui(
            api_key=api_key,
            model=model,
            timeout_seconds=timeout_seconds,
            base_url=base_url,
        )

    def test_proposal_connection(
        self,
        *,
        api_key: str | None,
        model: str,
        timeout_seconds: int | float,
        base_url: str | None = None,
    ) -> dict[str, Any]:
        """Exercise a candidate Proposal model without changing the binding."""

        config = self._gui_provider_config(
            api_key=api_key,
            model=model,
            timeout_seconds=timeout_seconds,
            base_url=base_url,
        )
        result = dict(test_proposal_provider(config))
        status = config.readiness()
        result.update({
            "provider": status["provider"],
            "configured": bool(result.get("ok")),
            "api_key_configured": bool(status["api_key_configured"]),
            "persistence": False,
            "status": status,
        })
        return result

    def configure_proposal_provider(
        self,
        *,
        api_key: str | None,
        model: str,
        timeout_seconds: int | float,
        base_url: str | None = None,
    ) -> dict[str, Any]:
        """Test then atomically bind Outline and Knowledge Proposal executors.

        The binding is intentionally session-memory only.  A failed probe never
        replaces an existing working executor and does not write configuration.
        """

        config = self._gui_provider_config(
            api_key=api_key,
            model=model,
            timeout_seconds=timeout_seconds,
            base_url=base_url,
        )
        result = dict(test_proposal_provider(config))
        if not result.get("ok"):
            result.update({"applied": False, "persistence": False})
            return result
        try:
            outline_executor, knowledge_executor, selected = build_proposal_executors(config)
        except Exception:
            return {
                **result,
                "ok": False,
                "applied": False,
                "code": PROPOSAL_BACKEND_UNAVAILABLE,
                "message": "Proposal provider could not be composed.",
                "persistence": False,
            }
        if outline_executor is None or knowledge_executor is None:
            return {
                **result,
                "ok": False,
                "applied": False,
                "code": PROPOSAL_BACKEND_UNAVAILABLE,
                "message": "Proposal provider could not be composed.",
                "persistence": False,
            }
        with self._proposal_provider_lock:
            self.outlines.proposal_executor = outline_executor
            self.knowledge.core.proposal_executor = knowledge_executor
            self.proposal_provider_config = selected
            status = selected.readiness()
        return {
            **result,
            "ok": True,
            "applied": True,
            "configured": True,
            "persistence": False,
            "status": status,
            **status,
        }


def build_application(
    library_root: Path,
    runtime_service: Any,
    **kwargs: Any,
) -> GuiApplicationService:
    """Compose the GUI with the configured Proposal executors."""

    return GuiApplicationService(library_root, runtime_service, **kwargs)
