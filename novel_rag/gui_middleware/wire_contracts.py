from __future__ import annotations

import dataclasses
import math
import re
import types
from collections.abc import Mapping as ABCMapping
from enum import Enum
from typing import (
    Any,
    ForwardRef,
    Literal,
    Mapping,
    TypeAlias,
    Union,
    get_args,
    get_origin,
    get_type_hints,
)

from ..proposal_execution.config import _BASE_URL_PATTERN
from .errors import GuiMiddlewareError
from .schema_tools import dataclass_json_schema


@dataclasses.dataclass(frozen=True)
class LogicalScopeRequest:
    kind: str
    story_id: str
    timeline_id: str


@dataclasses.dataclass(frozen=True)
class ProjectSpec:
    title: str
    story_id: str
    initial_timeline_id: str
    description: str = ""
    initial_timeline_name: str = "主时间线"
    language: str = "zh-CN"
    inherit_shared: bool = True


@dataclasses.dataclass(frozen=True)
class CreateProjectRequest:
    command_id: str
    project: ProjectSpec


@dataclasses.dataclass(frozen=True)
class StartChapterRequest:
    command_id: str
    story_id: str
    timeline_id: str
    volume: int
    chapter: int
    expected_outline_snapshot_token: str
    task_id: str
    scene: int | None = None


@dataclasses.dataclass(frozen=True)
class TaskCommandRequest:
    command_id: str
    story_id: str
    timeline_id: str
    task_id: str


@dataclasses.dataclass(frozen=True)
class RetryTaskRequest(TaskCommandRequest):
    stage: str


@dataclasses.dataclass(frozen=True)
class AuthorizeRevisionRequest(TaskCommandRequest):
    snapshot_token: str
    draft_sha256: str
    revision_plan_sha256: str
    authorized_action_ids: list[str]


@dataclasses.dataclass(frozen=True)
class ApproveDraftRequest(TaskCommandRequest):
    snapshot_token: str
    draft_sha256: str


@dataclasses.dataclass(frozen=True)
class SubmitAuthorEditRequest(TaskCommandRequest):
    expected_snapshot_token: str
    base_artifact_id: str
    base_draft_sha256: str
    edited_content: str


@dataclasses.dataclass(frozen=True)
class SaveEditorWorkspaceRequest:
    expected_workspace_revision: int
    base_artifact_id: str
    base_sha256: str
    editor_content: str


@dataclasses.dataclass(frozen=True)
class DiscardEditorWorkspaceRequest:
    expected_workspace_revision: int


@dataclasses.dataclass(frozen=True)
class ScopedCommandRequest:
    command_id: str
    target_scope: LogicalScopeRequest


@dataclasses.dataclass(frozen=True)
class ProposalAnalysisRequest(ScopedCommandRequest):
    """Snapshot-bound claim for one semantic analyze/retry attempt."""

    expected_snapshot_token: str


@dataclasses.dataclass(frozen=True)
class CreateOutlineEditProposalRequest(ScopedCommandRequest):
    expected_outline_snapshot_token: str


@dataclasses.dataclass(frozen=True)
class ProposalProviderConfigRequest:
    """Session-only Proposal provider settings accepted by the local GUI."""

    api_key: str = dataclasses.field(repr=False)
    model: str
    timeout_seconds: int | float
    base_url: str = ""

    def __post_init__(self) -> None:
        key = self.api_key.strip() if isinstance(self.api_key, str) else ""
        model = self.model.strip() if isinstance(self.model, str) else ""
        timeout = self.timeout_seconds
        base_url = self.base_url.strip() if isinstance(self.base_url, str) else ""
        if not key or len(key) > 4096:
            raise GuiMiddlewareError("INVALID_REQUEST", "api_key must be a non-empty value.")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", model):
            raise GuiMiddlewareError("INVALID_REQUEST", "model has an invalid value.")
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(float(timeout))
            or not 0 < float(timeout) <= 3600
        ):
            raise GuiMiddlewareError("INVALID_REQUEST", "timeout_seconds must be between 0 and 3600.")
        if base_url and not _BASE_URL_PATTERN.fullmatch(base_url):
            raise GuiMiddlewareError("INVALID_REQUEST", "base_url has an invalid value.")
        object.__setattr__(self, "api_key", key)
        object.__setattr__(self, "model", model)
        object.__setattr__(self, "timeout_seconds", float(timeout))
        object.__setattr__(self, "base_url", base_url.rstrip("/"))


# Descriptive aliases keep both endpoint names readable without introducing
# separate wire shapes that could drift.
ProposalProviderTestRequest = ProposalProviderConfigRequest
ProposalProviderConfigureRequest = ProposalProviderConfigRequest


JsonPrimitive: TypeAlias = str | int | float | bool | None
JsonValue: TypeAlias = JsonPrimitive | list["JsonValue"] | dict[str, "JsonValue"]


class OutlineLevel(str, Enum):
    SERIES = "series"
    VOLUME = "volume"
    CHAPTER = "chapter"
    SCENE = "scene"


class OutlineOperationIntention(str, Enum):
    ADD = "add"
    REPLACE = "replace"


class OutlineVersionMode(str, Enum):
    AUTO_INCREMENT = "auto_increment"
    NEW_VERSION = "new_version"
    EXACT = "exact"


class OutlineExactVersionMode(str, Enum):
    EXACT = "exact"


@dataclasses.dataclass(frozen=True)
class OutlineExactVersionIntention:
    mode: OutlineExactVersionMode
    version: str


OutlineVersionIntention: TypeAlias = (
    OutlineVersionMode | OutlineExactVersionIntention
)


@dataclasses.dataclass(frozen=True)
class OutlineCoordinateIntention:
    volume: int | None = None
    chapter: int | None = None
    scene: int | None = None


@dataclasses.dataclass(frozen=True)
class OutlineConstraint:
    content: str
    constraint_id: str | None = None
    order: int | None = None


class OutlineOverrideOperation(str, Enum):
    REPLACE = "replace"
    REMOVE = "remove"
    NARROW = "narrow"


class OutlineOverrideStrength(str, Enum):
    NORMAL = "normal"
    HARD = "hard"


@dataclasses.dataclass(frozen=True)
class OutlineOverrideTarget:
    document_key: str
    constraint_id: str


@dataclasses.dataclass(frozen=True)
class OutlineOverride:
    target: OutlineOverrideTarget
    operation: OutlineOverrideOperation
    reason: str
    override_strength: OutlineOverrideStrength = OutlineOverrideStrength.NORMAL
    override_id: str | None = None


@dataclasses.dataclass(frozen=True)
class OutlineNode:
    content: str
    order: int | None = None
    title: str = ""
    constraint_kind: str = "ordinary"
    required_result: str = ""
    tags: list[str] = dataclasses.field(default_factory=list)


@dataclasses.dataclass(frozen=True)
class OutlineContent:
    """Editable subset of the repository's normalized Outline body."""

    summary: str = ""
    opening_state: str = ""
    required_result: str = ""
    ending_state: str = ""
    goals: list[OutlineConstraint | str] = dataclasses.field(default_factory=list)
    must_happen: list[OutlineConstraint | str] = dataclasses.field(default_factory=list)
    must_preserve: list[OutlineConstraint | str] = dataclasses.field(default_factory=list)
    should_happen: list[OutlineConstraint | str] = dataclasses.field(default_factory=list)
    may_happen: list[OutlineConstraint | str] = dataclasses.field(default_factory=list)
    must_not_happen: list[OutlineConstraint | str] = dataclasses.field(default_factory=list)
    required_events: list[OutlineConstraint | str] = dataclasses.field(default_factory=list)
    required_order: list[OutlineConstraint | str] = dataclasses.field(default_factory=list)
    required_dialogue: list[OutlineConstraint | str] = dataclasses.field(default_factory=list)
    required_images: list[OutlineConstraint | str] = dataclasses.field(default_factory=list)
    required_reveals: list[OutlineConstraint | str] = dataclasses.field(default_factory=list)
    forbidden_reveals: list[OutlineConstraint | str] = dataclasses.field(default_factory=list)
    character_changes: list[OutlineConstraint | str] = dataclasses.field(default_factory=list)
    relationship_changes: list[OutlineConstraint | str] = dataclasses.field(default_factory=list)
    future_hooks: list[OutlineConstraint | str] = dataclasses.field(default_factory=list)
    nodes: list[OutlineNode | str] = dataclasses.field(default_factory=list)
    overrides: list[OutlineOverride] = dataclasses.field(default_factory=list)
    scene_context: JsonValue | None = None


@dataclasses.dataclass(frozen=True)
class OutlineEditableProposalDocument:
    proposal_document_id: str
    title: str
    level: OutlineLevel
    outline_id: str | None
    coordinate_intention: OutlineCoordinateIntention
    content: OutlineContent
    operation_intention: OutlineOperationIntention
    version_intention: OutlineVersionIntention | None = None
    included: bool = True


@dataclasses.dataclass(frozen=True)
class KnowledgeKind(str, Enum):
    CHARACTER_REFERENCE = "character_reference"
    WORLD_REFERENCE = "world_reference"
    RELATIONSHIP = "relationship"
    CANON_CHANGE = "canon_change"
    OUTLINE = "outline"
    CHARACTER_STATE_PROPOSAL = "character_state_proposal"
    WORLD_STATE_PROPOSAL = "world_state_proposal"
    WRITING_RULE = "writing_rule"
    JUDGMENT_SPEC = "judgment_spec"
    GENERATOR_SPEC = "generator_spec"
    AUDIT_SPEC = "audit_spec"
    STYLE_MATERIAL = "style_material"


class KnowledgeVersionIntention(str, Enum):
    NEW = "new"
    NEW_VERSION = "new_version"
    INCREMENT = "increment"
    REPLACE = "replace"


@dataclasses.dataclass(frozen=True)
class KnowledgeEditableProposalDocument:
    proposal_document_id: str
    title: str
    knowledge_kind: KnowledgeKind
    entity: str | None
    normalized_content: JsonValue
    document_key_intention: str
    version_intention: KnowledgeVersionIntention | None
    retrieval_queries: list[str]
    included: bool = True


def _duplicate_proposal_document_ids(documents: list[Any] | tuple[Any, ...]) -> list[str]:
    seen: set[str] = set()
    duplicates: list[str] = []
    for document in documents:
        proposal_id = str(getattr(document, "proposal_document_id", ""))
        if proposal_id in seen and proposal_id not in duplicates:
            duplicates.append(proposal_id)
        seen.add(proposal_id)
    return duplicates


@dataclasses.dataclass(frozen=True)
class UpdateOutlineProposalRequest(ScopedCommandRequest):
    expected_snapshot_token: str
    documents: list[OutlineEditableProposalDocument]

    def __post_init__(self) -> None:
        duplicates = _duplicate_proposal_document_ids(self.documents)
        if duplicates:
            raise GuiMiddlewareError(
                "INVALID_REQUEST",
                "Duplicate proposal_document_id: " + ", ".join(duplicates),
            )


@dataclasses.dataclass(frozen=True)
class UpdateKnowledgeProposalRequest(ScopedCommandRequest):
    expected_snapshot_token: str
    documents: list[KnowledgeEditableProposalDocument]

    def __post_init__(self) -> None:
        duplicates = _duplicate_proposal_document_ids(self.documents)
        if duplicates:
            raise GuiMiddlewareError(
                "INVALID_REQUEST",
                "Duplicate proposal_document_id: " + ", ".join(duplicates),
            )


@dataclasses.dataclass(frozen=True)
class SplitKnowledgeProposalDocumentRequest(ScopedCommandRequest):
    expected_snapshot_token: str
    proposal_document_id: str
    split_offset: int

    def __post_init__(self) -> None:
        if self.split_offset <= 0:
            raise GuiMiddlewareError("INVALID_REQUEST", "split_offset must be greater than zero.")


def validate_proposal_document_ids(
    documents: list[Any] | tuple[Any, ...],
    expected_ids: set[str] | frozenset[str] | list[str] | tuple[str, ...],
) -> None:
    """Validate immutable document selectors at the service boundary."""

    duplicates = _duplicate_proposal_document_ids(documents)
    if duplicates:
        raise GuiMiddlewareError(
            "INVALID_REQUEST",
            "Duplicate proposal_document_id: " + ", ".join(duplicates),
        )
    allowed = {str(value) for value in expected_ids}
    actual = {
        str(getattr(document, "proposal_document_id", ""))
        for document in documents
    }
    missing = sorted(allowed - actual)
    unknown = sorted(actual - allowed)
    if unknown:
        raise GuiMiddlewareError(
            "INVALID_REQUEST",
            "Unknown proposal_document_id: " + ", ".join(unknown),
        )
    if missing:
        raise GuiMiddlewareError(
            "INVALID_REQUEST",
            "Missing proposal_document_id: " + ", ".join(missing),
        )


# Descriptive alias for callers that validate selector lists rather than rows.
validate_proposal_selectors = validate_proposal_document_ids


@dataclasses.dataclass(frozen=True)
class ApprovedDocumentIdentity:
    proposal_document_id: str
    normalized_document_sha256: str


@dataclasses.dataclass(frozen=True)
class ExactImportConfirmationRequest(ScopedCommandRequest):
    expected_snapshot_token: str
    approved_plan_sha256: str
    documents: list[ApprovedDocumentIdentity]


COMMAND_REQUEST_TYPES: dict[str, type[Any]] = {
    "start_chapter": StartChapterRequest,
    "resume_task": TaskCommandRequest,
    "cancel_task": TaskCommandRequest,
    "retry_task": RetryTaskRequest,
    "authorize_revision": AuthorizeRevisionRequest,
    "approve_draft": ApproveDraftRequest,
    "submit_author_edit": SubmitAuthorEditRequest,
}

WIRE_CONTRACT_TYPES = (
    LogicalScopeRequest,
    ProjectSpec,
    CreateProjectRequest,
    StartChapterRequest,
    TaskCommandRequest,
    RetryTaskRequest,
    AuthorizeRevisionRequest,
    ApproveDraftRequest,
    SubmitAuthorEditRequest,
    SaveEditorWorkspaceRequest,
    DiscardEditorWorkspaceRequest,
    ScopedCommandRequest,
    ProposalAnalysisRequest,
    CreateOutlineEditProposalRequest,
    ProposalProviderConfigRequest,
    OutlineCoordinateIntention,
    OutlineConstraint,
    OutlineOverrideTarget,
    OutlineOverride,
    OutlineNode,
    OutlineContent,
    OutlineExactVersionIntention,
    OutlineEditableProposalDocument,
    UpdateOutlineProposalRequest,
    KnowledgeEditableProposalDocument,
    UpdateKnowledgeProposalRequest,
    SplitKnowledgeProposalDocumentRequest,
    ApprovedDocumentIdentity,
    ExactImportConfirmationRequest,
)


def _coerce(annotation: Any, value: Any, field_name: str) -> Any:
    if isinstance(annotation, ForwardRef):
        if annotation.__forward_arg__ == "JsonValue":
            return _coerce_json_value(value, field_name)
        raise GuiMiddlewareError("INVALID_REQUEST", f"{field_name} has an unsupported type.")
    if annotation is Any:
        return value
    origin = get_origin(annotation)
    args = get_args(annotation)
    if isinstance(annotation, type) and issubclass(annotation, Enum):
        try:
            return annotation(value)
        except (TypeError, ValueError) as exc:
            raise GuiMiddlewareError("INVALID_REQUEST", f"{field_name} has an invalid value.") from exc
    if dataclasses.is_dataclass(annotation):
        if not isinstance(value, Mapping):
            raise GuiMiddlewareError("INVALID_REQUEST", f"{field_name} must be an object.")
        return parse_wire_contract(annotation, value)
    if origin is Literal:
        if value not in args:
            raise GuiMiddlewareError("INVALID_REQUEST", f"{field_name} has an invalid value.")
        return value
    if origin in (Union, types.UnionType):
        if value is None and type(None) in args:
            return None
        failures: list[GuiMiddlewareError] = []
        for candidate in args:
            if candidate is type(None):
                continue
            try:
                return _coerce(candidate, value, field_name)
            except GuiMiddlewareError as exc:
                failures.append(exc)
        if failures:
            # Preserve the most useful nested contract error (especially an
            # unknown field) instead of hiding it behind a union type error.
            raise failures[0]
        raise GuiMiddlewareError("INVALID_REQUEST", f"{field_name} has an invalid type.")
    if origin in (list, tuple):
        if not isinstance(value, list):
            raise GuiMiddlewareError("INVALID_REQUEST", f"{field_name} must be an array.")
        if origin is tuple and len(args) > 1 and args[-1] is not Ellipsis and len(value) != len(args):
            raise GuiMiddlewareError("INVALID_REQUEST", f"{field_name} has an invalid length.")
        if origin is tuple and len(args) > 1 and args[-1] is not Ellipsis:
            converted = [_coerce(item_type, item, f"{field_name}[{index}]") for index, (item_type, item) in enumerate(zip(args, value))]
        else:
            item_type = args[0] if args else Any
            converted = [_coerce(item_type, item, f"{field_name}[{index}]") for index, item in enumerate(value)]
        return tuple(converted) if origin is tuple else converted
    if origin in (dict, Mapping, ABCMapping):
        if not isinstance(value, Mapping):
            raise GuiMiddlewareError("INVALID_REQUEST", f"{field_name} must be an object.")
        key_type = args[0] if args else str
        value_type = args[1] if len(args) > 1 else Any
        converted: dict[Any, Any] = {}
        for key, item in value.items():
            converted_key = _coerce(key_type, key, f"{field_name}.<key>")
            converted[converted_key] = _coerce(value_type, item, f"{field_name}.{key}")
        return converted
    if annotation in (str, int, float, bool):
        if type(value) is not annotation:
            raise GuiMiddlewareError("INVALID_REQUEST", f"{field_name} has an invalid type.")
        return value
    return value


def _coerce_json_value(value: Any, field_name: str) -> JsonValue:
    if value is None or type(value) in (str, int, float, bool):
        return value
    if isinstance(value, list):
        return [_coerce_json_value(item, f"{field_name}[{index}]") for index, item in enumerate(value)]
    if isinstance(value, Mapping):
        result: dict[str, JsonValue] = {}
        for key, item in value.items():
            if type(key) is not str:
                raise GuiMiddlewareError("INVALID_REQUEST", f"{field_name} has a non-string object key.")
            result[key] = _coerce_json_value(item, f"{field_name}.{key}")
        return result
    raise GuiMiddlewareError("INVALID_REQUEST", f"{field_name} has an invalid JSON value.")


def parse_wire_contract(contract: type[Any], value: Mapping[str, Any]) -> Any:
    if not isinstance(value, Mapping):
        raise GuiMiddlewareError("INVALID_REQUEST", "Request must be an object.")
    hints = get_type_hints(contract)
    fields = {field.name: field for field in dataclasses.fields(contract)}
    unknown = sorted(set(value) - set(fields))
    if unknown:
        raise GuiMiddlewareError("INVALID_REQUEST", f"Unknown request fields: {', '.join(unknown)}")
    kwargs: dict[str, Any] = {}
    for name, field in fields.items():
        if name in value:
            kwargs[name] = _coerce(hints.get(name, Any), value[name], name)
        elif field.default is dataclasses.MISSING and field.default_factory is dataclasses.MISSING:
            raise GuiMiddlewareError("INVALID_REQUEST", f"Missing required request field: {name}")
    return contract(**kwargs)


def as_kwargs(contract: Any) -> dict[str, Any]:
    value = _wire_value(contract)
    if not isinstance(value, dict):
        raise TypeError("wire contract must serialize to an object")
    return value


def _wire_value(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if dataclasses.is_dataclass(value):
        return {
            field.name: _wire_value(getattr(value, field.name))
            for field in dataclasses.fields(value)
        }
    if isinstance(value, list):
        return [_wire_value(item) for item in value]
    if isinstance(value, tuple):
        return [_wire_value(item) for item in value]
    if isinstance(value, Mapping):
        return {str(key): _wire_value(item) for key, item in value.items()}
    return value


def export_wire_json_schemas() -> dict[str, Any]:
    return {
        contract.__name__: {
            **dataclass_json_schema(contract, require_all=False),
            "x-contract-kind": "request",
        }
        for contract in WIRE_CONTRACT_TYPES
    }
