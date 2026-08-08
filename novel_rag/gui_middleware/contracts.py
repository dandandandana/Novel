from __future__ import annotations

import dataclasses
from typing import Any, ClassVar

from .schema_tools import dataclass_json_schema


SCHEMA_VERSION = "novel-gui-v1.0"
UNKNOWN_FIELD_POLICY = "ignore"


@dataclasses.dataclass(frozen=True)
class GuiContract:
    schema_version: str = SCHEMA_VERSION
    unknown_field_policy: str = UNKNOWN_FIELD_POLICY

    contract_name: ClassVar[str] = "GuiContract"

    def as_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass(frozen=True)
class ActionCapability(GuiContract):
    contract_name: ClassVar[str] = "ActionCapability"
    command: str = "unknown"
    enabled: bool = False
    label: str = "需要新版客户端支持"
    description: str = ""
    danger: str = "unknown"
    required_fields: tuple[str, ...] = ()
    reason_code: str | None = None


@dataclasses.dataclass(frozen=True)
class ProductionEffectView(GuiContract):
    contract_name: ClassVar[str] = "ProductionEffectView"
    status: str = "unknown"
    message: str = "当前无法确认正式资料状态，请查看开发者诊断。"
    evidence: dict[str, Any] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass(frozen=True)
class PresentedError(GuiContract):
    contract_name: ClassVar[str] = "PresentedError"
    code: str = "UNKNOWN"
    message: str = "发生未知错误。"
    recoverable: bool = False
    recommended_action: str = "刷新当前页面后重试。"
    story_id: str | None = None
    timeline_id: str | None = None
    task_id: str | None = None
    production_effect: dict[str, Any] = dataclasses.field(default_factory=dict)
    developer_reference: str | None = None


@dataclasses.dataclass(frozen=True)
class BookshelfView(GuiContract):
    contract_name: ClassVar[str] = "BookshelfView"
    books: tuple[dict[str, Any], ...] = ()
    generated_at: str | None = None


@dataclasses.dataclass(frozen=True)
class BookHomeView(GuiContract):
    contract_name: ClassVar[str] = "BookHomeView"
    story: dict[str, Any] = dataclasses.field(default_factory=dict)
    timelines: tuple[dict[str, Any], ...] = ()
    published_summary: dict[str, Any] | None = None


@dataclasses.dataclass(frozen=True)
class ChapterDirectoryView(GuiContract):
    contract_name: ClassVar[str] = "ChapterDirectoryView"
    story_id: str = ""
    timeline_id: str = ""
    chapters: tuple[dict[str, Any], ...] = ()


@dataclasses.dataclass(frozen=True)
class TaskSnapshotView(GuiContract):
    contract_name: ClassVar[str] = "TaskSnapshotView"
    story_id: str = ""
    timeline_id: str = ""
    task_id: str = ""
    active_task_id: str | None = None
    runtime_state: str = "UNKNOWN"
    checkpoint: dict[str, Any] | None = None
    artifacts: dict[str, Any] = dataclasses.field(default_factory=dict)
    active_draft: dict[str, Any] | None = None
    runtime_capabilities: tuple[dict[str, Any], ...] = ()
    runtime_progress: dict[str, Any] = dataclasses.field(default_factory=dict)
    snapshot_token: str = ""
    production_effect: dict[str, Any] = dataclasses.field(default_factory=dict)
    updated_at: str | None = None


@dataclasses.dataclass(frozen=True)
class ChapterWorkspaceView(GuiContract):
    contract_name: ClassVar[str] = "ChapterWorkspaceView"
    story: dict[str, Any] = dataclasses.field(default_factory=dict)
    timeline: dict[str, Any] = dataclasses.field(default_factory=dict)
    chapter: dict[str, Any] = dataclasses.field(default_factory=dict)
    canonical_status: str = "none"
    working_status: str = "unknown"
    display_status: str = "状态需要新版客户端支持"
    active_task_id: str | None = None
    selected_task_id: str | None = None
    task_history: tuple[dict[str, Any], ...] = ()
    outline: dict[str, Any] = dataclasses.field(default_factory=dict)
    canonical: dict[str, Any] = dataclasses.field(default_factory=dict)
    draft: dict[str, Any] = dataclasses.field(default_factory=dict)
    review: dict[str, Any] = dataclasses.field(default_factory=dict)
    revision: dict[str, Any] = dataclasses.field(default_factory=dict)
    approval: dict[str, Any] = dataclasses.field(default_factory=dict)
    available_actions: tuple[dict[str, Any], ...] = ()
    snapshot_token: str | None = None
    production_effect: dict[str, Any] = dataclasses.field(default_factory=dict)
    developer_available: bool = False


@dataclasses.dataclass(frozen=True)
class ReviewView(GuiContract):
    contract_name: ClassVar[str] = "ReviewView"
    task_id: str = ""
    audit: dict[str, Any] = dataclasses.field(default_factory=dict)
    content_ref: str | None = None


@dataclasses.dataclass(frozen=True)
class RevisionView(GuiContract):
    contract_name: ClassVar[str] = "RevisionView"
    task_id: str = ""
    draft_sha256: str | None = None
    revision_plan_sha256: str | None = None
    actions: tuple[dict[str, Any], ...] = ()
    authorization: dict[str, Any] | None = None


@dataclasses.dataclass(frozen=True)
class ApprovalView(GuiContract):
    contract_name: ClassVar[str] = "ApprovalView"
    task_id: str = ""
    revised_draft_sha256: str | None = None
    draft_artifact_id: str | None = None
    draft_sha256: str | None = None
    producer: str | None = None
    approval_id: str | None = None
    ready: bool = False


@dataclasses.dataclass(frozen=True)
class WritebackView(GuiContract):
    contract_name: ClassVar[str] = "WritebackView"
    task_id: str = ""
    preview: dict[str, Any] | None = None
    state_delta: dict[str, Any] | None = None
    production_effect: dict[str, Any] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass(frozen=True)
class DeveloperSnapshot(GuiContract):
    contract_name: ClassVar[str] = "DeveloperSnapshot"
    task_id: str = ""
    lifecycle: dict[str, Any] = dataclasses.field(default_factory=dict)
    attempts: dict[str, Any] = dataclasses.field(default_factory=dict)
    checkpoint: dict[str, Any] | None = None
    artifacts: tuple[dict[str, Any], ...] = ()
    last_error: dict[str, Any] | None = None
    safety: dict[str, Any] = dataclasses.field(default_factory=dict)
    active_draft: dict[str, Any] | None = None
    artifact_invalidations: tuple[dict[str, Any], ...] = ()


@dataclasses.dataclass(frozen=True)
class DeveloperOverviewView(GuiContract):
    contract_name: ClassVar[str] = "DeveloperOverviewView"
    developer_capability_enabled: bool = True
    story_id: str = ""
    timeline_id: str = ""
    tasks: tuple[dict[str, Any], ...] = ()
    modules: tuple[dict[str, Any], ...] = ()


@dataclasses.dataclass(frozen=True)
class DeveloperModuleView(GuiContract):
    contract_name: ClassVar[str] = "DeveloperModuleView"
    module_id: str = ""
    task_id: str = ""
    available: bool = False
    reason_code: str | None = None
    data: dict[str, Any] = dataclasses.field(default_factory=dict)


CONTRACT_TYPES = (
    BookshelfView, BookHomeView, ChapterDirectoryView, ChapterWorkspaceView,
    TaskSnapshotView, ReviewView, RevisionView, ApprovalView, WritebackView,
    ActionCapability, PresentedError, ProductionEffectView, DeveloperSnapshot,
    DeveloperOverviewView, DeveloperModuleView,
)

ENUMS = {
    "ActionCapability.danger": ["none", "confirm", "dangerous", "unknown"],
    "ProductionEffectView.status": ["verified_unchanged", "commit_verified", "rollback_verified", "pending_verification", "unknown"],
    "ChapterWorkspaceView.canonical_status": ["none", "committed", "unknown"],
    "ChapterWorkspaceView.working_status": ["idle", "outline_only", "preparing", "generating", "reviewing", "revising", "awaiting_approval", "saving", "failed", "unknown"],
}


def export_json_schemas() -> dict[str, Any]:
    """Export typed read-model schemas without duplicating their annotations."""
    result: dict[str, Any] = {}
    for contract in CONTRACT_TYPES:
        schema = dataclass_json_schema(contract, require_all=True)
        for field in dataclasses.fields(contract):
            enum = ENUMS.get(f"{contract.contract_name}.{field.name}")
            if enum:
                schema["properties"][field.name]["enum"] = enum
        schema["additionalProperties"] = True
        schema["x-contract-kind"] = "response"
        result[contract.contract_name] = schema
    return result
