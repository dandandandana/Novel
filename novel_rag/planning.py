from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Mapping, Protocol, Sequence

import yaml

from .documents import RagDocument, load_document, read_yaml_mapping, registry_values
from .index import SqliteIndex
from .judgment_contract import (
    DISPOSITION_ENUM,
    JUDGMENT_CONTRACT_VERSION,
    REQUIRED_ROOT_FIELDS,
    TREATMENT_ENUM,
    JudgmentCanonicalizationError,
    build_invariant_snapshot,
    canonicalize_generation_plan,
    collect_contract_issues,
    contract_facts,
    expected_outline_node_ids,
    invariant_diff,
    parse_response,
    raw_response_text,
)
from .layout import (
    PLANNING_ARTIFACT_FILES,
    planning_artifact_path,
    planning_current_task_root,
    shared_root,
    story_index_path,
    story_registry_root,
    story_root,
    story_runtime_root,
)
from .outline import (
    OutlineConflictError,
    OutlineError,
    OutlineStack,
    ensure_within_workspace,
    get_outline_stack,
    resolve_outline_contract,
)
from .service import load_valid_documents


PLANNING_STAGE_ORDER = (
    "validate_request",
    "outline_stack",
    "outline_resolve",
    "ruler_retrieval",
    "ruler_input",
    "ruler",
    "execution_contract_validation",
    "writing_context",
    "judgment_retrieval",
    "judgment_input",
    "judgment",
    "generation_plan_validation",
    "stop_before_generator",
)

EXECUTION_LIST_FIELDS = (
    "must_happen",
    "must_preserve",
    "must_not_happen",
    "forbidden_reveals",
    "canon_limits",
    "character_limits",
    "active_generation_rules",
    "active_style_rules",
    "allowed_inventions",
    "unresolved_but_nonblocking",
    "blocking_unknowns",
    "exception_permissions",
    "authority_notes",
)

OUTLINE_CONSTRAINT_FIELDS = (
    "inherited_goals",
    "must_happen",
    "must_preserve",
    "should_happen",
    "may_happen",
    "must_not_happen",
    "required_events",
    "required_order",
    "required_dialogue",
    "required_images",
    "required_reveals",
    "forbidden_reveals",
    "character_changes",
    "relationship_changes",
    "future_hooks",
)

RULER_FORBIDDEN_KEYS = {
    "generation_plan",
    "chapter_core",
    "scene_order",
    "scenes",
    "importance",
    "judgment_basis",
    "treatment",
    "relative_weight",
    "max_sentences",
    "max_paragraphs",
}

GENERATION_REQUIRED_SECTIONS = REQUIRED_ROOT_FIELDS

PROTECTED_STORY_DIRS = ("history", "character-state", "world-state", "canon", "outline", "registry")


class PlanningPipelineError(RuntimeError):
    def __init__(
        self,
        code: str,
        stage: str,
        message: str,
        *,
        retryable: bool = False,
        source_ids: Sequence[str] | None = None,
        details: Mapping[str, Any] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.stage = stage
        self.retryable = retryable
        self.source_ids = tuple(str(value) for value in (source_ids or ()))
        self.details = dict(details or {})

    def as_dict(self) -> dict[str, Any]:
        return {
            "planning_error": {
                "code": self.code,
                "stage": self.stage,
                "message": str(self),
                "retryable": self.retryable,
                "source_ids": list(self.source_ids),
                "details": self.details,
            }
        }


class PlanningExecutorFailure(RuntimeError):
    """Safe provider-neutral failure raised by an injected stage executor."""

    def __init__(self, kind: str, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.kind = kind
        self.retryable = retryable


class PlanningStageExecutor(Protocol):
    def run(
        self,
        stage: Literal["ruler", "judgment", "judgment_output_repair"],
        system_spec: str,
        payload: Mapping[str, object],
        output_schema: Mapping[str, object],
    ) -> Mapping[str, object] | str:
        ...


@dataclass(frozen=True)
class PlanningOutlinePreparation:
    request: dict[str, Any]
    stack: OutlineStack
    stack_value: dict[str, Any]
    resolved_outline_contract: dict[str, Any]


@dataclass(frozen=True)
class StageModuleSelection:
    module_type: str
    documents: tuple[RagDocument, ...]
    system_spec: str
    output_schema: dict[str, Any]

    @property
    def document_ids(self) -> list[str]:
        return [document.document_id for document in self.documents]

    def summaries(self) -> list[dict[str, Any]]:
        return [_module_summary(document) for document in self.documents]


@dataclass(frozen=True)
class PersistentStateSnapshot:
    files: dict[str, dict[str, Any]]
    databases: dict[str, dict[str, Any]]
    digest: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "digest": self.digest,
            "file_count": len(self.files),
            "database_count": len(self.databases),
            "files": self.files,
            "databases": self.databases,
        }


def _stable_hash(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _ensure_child(
    path: Path,
    parent: Path,
    label: str,
    *,
    workspace_root: Path | None = None,
) -> Path:
    authority = (workspace_root or parent.resolve()).resolve()
    target = ensure_within_workspace(path, workspace_root=authority)
    root = ensure_within_workspace(parent, workspace_root=authority)
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise PlanningPipelineError("WORKSPACE_VIOLATION", "workspace", f"{label} 越界: {target}") from exc
    return target


def build_planning_request(
    *,
    story_id: str,
    timeline_id: str,
    volume: int,
    chapter: int,
    arc: str | None = None,
    scene: int | None = None,
    task_type: str = "chapter_generation",
    scene_types: Sequence[str] | None = None,
    start_point: str = "",
    end_point: str = "",
    target_length: int | None = None,
    output_mode: str = "planning",
    user_request: str = "按当前大纲建立生成计划",
) -> dict[str, Any]:
    if not story_id or not timeline_id:
        raise PlanningPipelineError("RULER_INPUT_INVALID", "request", "story_id/timeline_id 必填")
    for name, value in (("volume", volume), ("chapter", chapter), ("scene", scene)):
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
            raise PlanningPipelineError("RULER_INPUT_INVALID", "request", f"{name} 必须是非负整数")
    if target_length is not None and (isinstance(target_length, bool) or target_length <= 0):
        raise PlanningPipelineError("RULER_INPUT_INVALID", "request", "target_length 必须是正整数或为空")
    request = {
        "story_id": story_id,
        "timeline_id": timeline_id,
        "arc": arc or "",
        "volume": volume,
        "chapter": chapter,
        "scene": scene,
        "task_type": task_type,
        "scene_types": list(dict.fromkeys(str(value) for value in (scene_types or ()) if str(value))),
        "start_point": start_point,
        "end_point": end_point,
        "target_length": target_length,
        "output_mode": output_mode,
        "user_request": user_request,
    }
    request["request_id"] = f"planning-{_stable_hash(request)[:16]}"
    return request


def _validate_registered_identity(library_root: Path, request: Mapping[str, Any]) -> None:
    stories, timelines = registry_values(library_root)
    story_id = str(request.get("story_id", ""))
    timeline_id = str(request.get("timeline_id", ""))
    if story_id not in stories:
        raise PlanningPipelineError("RULER_INPUT_INVALID", "request", f"未注册 story_id: {story_id}")
    if (story_id, timeline_id) not in timelines:
        raise PlanningPipelineError(
            "RULER_INPUT_INVALID", "request", f"未注册 timeline_id: {story_id}/{timeline_id}"
        )


def _with_contract_identity(contract: dict[str, Any], request: Mapping[str, Any]) -> dict[str, Any]:
    value = copy.deepcopy(contract)
    identity = value.setdefault("identity", {})
    if not isinstance(identity, dict):
        raise PlanningPipelineError("RULER_INPUT_INVALID", "outline_resolve", "resolved identity 必须是映射")
    identity["arc"] = request.get("arc", "")
    material = copy.deepcopy(value)
    material.pop("contract_id", None)
    value["contract_id"] = f"resolved-outline-{_stable_hash(material)[:16]}"
    value["source_trace"] = [
        {
            "document_key": source.get("document_key"),
            "outline_level": source.get("outline_level"),
            "path": source.get("path"),
            "source_file": source.get("source_file"),
            "version": source.get("version"),
        }
        for source in value.get("stack", [])
    ]
    return value


def prepare_outline_for_planning(
    library_root: Path,
    index_root: Path,
    planning_request: Mapping[str, Any],
    *,
    workspace_root: Path | None = None,
) -> PlanningOutlinePreparation:
    authority = (workspace_root or library_root.resolve().parent).resolve()
    library_root = _ensure_child(library_root.resolve(), authority, "知识库", workspace_root=authority)
    index_root = _ensure_child(index_root.resolve(), authority, "索引", workspace_root=authority)
    request = dict(planning_request)
    _validate_registered_identity(library_root, request)
    try:
        stack = get_outline_stack(
            library_root,
            index_root,
            story_id=str(request["story_id"]),
            timeline_id=str(request["timeline_id"]),
            volume=int(request["volume"]),
            chapter=int(request["chapter"]),
            scene=request.get("scene"),
            workspace_root=authority,
        )
    except OutlineConflictError as exc:
        raise PlanningPipelineError(
            "OUTLINE_RESOLVE_CONFLICT",
            "outline_stack",
            str(exc),
            source_ids=[item.get("conflict_id", "") for item in exc.conflicts],
            details={"conflicts": exc.conflicts},
        ) from exc
    except (OutlineError, OSError) as exc:
        raise PlanningPipelineError("OUTLINE_STACK_NOT_FOUND", "outline_stack", str(exc)) from exc

    required_levels = ["series", "volume", "chapter"]
    if request.get("scene") is not None:
        required_levels.append("scene")
    present = {source["outline_level"] for source in stack.sources}
    missing = [level for level in required_levels if level not in present]
    if missing:
        raise PlanningPipelineError(
            "OUTLINE_STACK_NOT_FOUND",
            "outline_stack",
            f"Planning 缺少 active Outline 层级: {', '.join(missing)}",
            details={"missing_levels": missing, "present_levels": sorted(present)},
        )
    try:
        resolved = resolve_outline_contract(stack)["resolved_outline_contract"]
    except OutlineConflictError as exc:
        raise PlanningPipelineError(
            "OUTLINE_RESOLVE_CONFLICT",
            "outline_resolve",
            str(exc),
            source_ids=[item.get("conflict_id", "") for item in exc.conflicts],
            details={"conflicts": exc.conflicts},
        ) from exc
    resolved = _with_contract_identity(resolved, request)
    stack_value = stack.as_dict()["outline_stack"]
    stack_value["scene_outline_required"] = request.get("scene") is not None
    stack_value["dynamic_scene_planning"] = request.get("scene") is None
    return PlanningOutlinePreparation(request, stack, stack_value, resolved)


def _active_versions(row: Mapping[str, Any]) -> list[str]:
    values = row.get("active_versions")
    if isinstance(values, list):
        return [str(value) for value in values if value]
    value = row.get("active_version")
    return [str(value)] if value else []


def _drop_source_rules(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _drop_source_rules(child) for key, child in value.items() if key != "source_rules"}
    if isinstance(value, list):
        return [_drop_source_rules(child) for child in value]
    return value


def _module_summary(document: RagDocument) -> dict[str, Any]:
    body = _drop_source_rules(document.body)
    section = body.get("rule") or body.get("judgment") or body.get("style") or body
    if not isinstance(section, dict):
        section = {"value": section}
    keep = (
        "purpose",
        "applies_when",
        "required_actions",
        "prohibited_actions",
        "prohibited_judgments",
        "decision_criteria",
        "validation",
        "mandatory_contract",
        "downstream_requirements",
        "importance_criteria",
        "merge_criteria",
        "budget_policy",
        "information_release_policy",
        "dialogue_planning_policy",
    )
    return {
        "document_id": document.document_id,
        "document_type": document.metadata.get("document_type"),
        "priority": document.metadata.get("priority"),
        "enforcement": document.metadata.get("enforcement"),
        "version": document.metadata.get("version"),
        "source_file": str(document.path.resolve()),
        "spec": {key: copy.deepcopy(section[key]) for key in keep if key in section},
    }


def _stage_output_schema(documents: Sequence[RagDocument], root: str) -> dict[str, Any]:
    required: list[str] = []
    for document in documents:
        section = document.body.get("rule") or document.body.get("judgment") or {}
        if not isinstance(section, dict):
            continue
        output = section.get("output_contract", {})
        if not isinstance(output, dict):
            continue
        if output.get("root") not in (None, root):
            raise PlanningPipelineError(
                "RULER_INPUT_INVALID" if root == "execution_contract" else "JUDGMENT_INPUT_INVALID",
                "module_selection",
                f"模块 {document.document_id} 输出 root 不兼容: {output.get('root')}",
                source_ids=[document.document_id],
            )
        for value in output.get("required_sections", []):
            if value not in required:
                required.append(str(value))
    # Persistent modules define the literary contract, while these fields are
    # the non-negotiable transport shape enforced by the current validators.
    # A real executor must see both; deterministic fixtures already emitted the
    # validator fields and therefore did not expose this mismatch.
    protocol_required = {
        "execution_contract": [
            "identity", "task", "outline_binding", "source_resolution",
            "continuity_limits", "downstream_requirements", *EXECUTION_LIST_FIELDS,
        ],
        "generation_plan": list(GENERATION_REQUIRED_SECTIONS),
    }.get(root, [])
    for value in protocol_required:
        if value not in required:
            required.append(value)
    schema: dict[str, Any] = {"root": root, "required_sections": required}
    if root == "generation_plan":
        schema.update(contract_facts())
    return schema


def select_active_modules(
    library_root: Path,
    *,
    story_id: str,
    timeline_id: str,
    module_type: str,
) -> StageModuleSelection:
    expected_document_type = {
        "rule": "rule",
        "judgment_spec": "judgment_spec",
        "style_audit": "style_audit",
    }.get(module_type)
    if expected_document_type is None:
        raise PlanningPipelineError("RULER_INPUT_INVALID", "module_selection", f"不支持模块类型: {module_type}")
    module_map = read_yaml_mapping(story_registry_root(library_root, story_id) / "module-map.yaml")
    rows = module_map.get("modules", [])
    matching = [
        row for row in rows if isinstance(row, dict)
        and row.get("story_id") == story_id
        and row.get("timeline_id") == timeline_id
        and row.get("module_type") == module_type
    ] if isinstance(rows, list) else []
    if not matching:
        defaults = read_yaml_mapping(shared_root(library_root) / "registry" / "module-defaults.yaml").get("modules", [])
        matching = [
            row for row in defaults if isinstance(row, dict) and row.get("module_type") == module_type
        ] if isinstance(defaults, list) else []
    active_ids: list[str] = []
    for row in matching:
        for document_id in _active_versions(row):
            if document_id not in active_ids:
                active_ids.append(document_id)
    if not active_ids and module_type in {"rule", "judgment_spec"}:
        raise PlanningPipelineError(
            "RULER_INPUT_INVALID" if module_type == "rule" else "JUDGMENT_INPUT_INVALID",
            "module_selection",
            f"没有 active {module_type} 模块",
        )
    documents, issues = load_valid_documents(library_root, story_id=story_id, include_shared=True)
    if issues:
        raise PlanningPipelineError(
            "RULER_INPUT_INVALID" if module_type != "judgment_spec" else "JUDGMENT_INPUT_INVALID",
            "module_selection",
            "模块加载前仓库校验失败",
            details={"issues": [f"{issue.path}: {issue.message}" for issue in issues[:20]]},
        )
    by_id = {document.document_id: document for document in documents}
    selected: list[RagDocument] = []
    for document_id in active_ids:
        document = by_id.get(document_id)
        if document is None:
            raise PlanningPipelineError(
                "RULER_INPUT_INVALID" if module_type != "judgment_spec" else "JUDGMENT_INPUT_INVALID",
                "module_selection",
                f"module-map 指向不存在文档: {document_id}",
                source_ids=[document_id],
            )
        if document.metadata.get("status") != "active" or document.metadata.get("document_type") != expected_document_type:
            raise PlanningPipelineError(
                "RULER_INPUT_INVALID" if module_type != "judgment_spec" else "JUDGMENT_INPUT_INVALID",
                "module_selection",
                f"module-map 指向非 active 或类型不匹配文档: {document_id}",
                source_ids=[document_id],
            )
        selected.append(document)
    root = "execution_contract" if module_type == "rule" else "generation_plan"
    system_spec = yaml.safe_dump(
        {"active_specs": [_drop_source_rules({"metadata": d.metadata, **d.body}) for d in selected]},
        allow_unicode=True,
        sort_keys=False,
        width=120,
    )
    return StageModuleSelection(module_type, tuple(selected), system_spec, _stage_output_schema(selected, root))


def _indexed_documents(
    library_root: Path,
    index_root: Path,
    story_id: str,
    timeline_id: str,
    document_type: str,
    statuses: Sequence[str],
) -> list[RagDocument]:
    database = story_index_path(index_root, story_id)
    if not database.is_file():
        raise PlanningPipelineError("RULER_INPUT_INVALID", "retrieval", f"故事索引不存在: {database}")
    rows = SqliteIndex(database).filter_documents(
        story_id,
        timeline_id,
        document_type=document_type,
        statuses=list(statuses),
    )
    root = story_root(library_root, story_id)
    documents: list[RagDocument] = []
    for row in rows:
        path = _ensure_child(Path(row.source_file), root, "检索来源")
        documents.append(load_document(path))
    return documents


def _coordinate(document: RagDocument) -> tuple[int, int, int]:
    metadata = document.metadata
    values = []
    for key in ("volume", "chapter", "scene"):
        value = metadata.get(key)
        values.append(value if isinstance(value, int) else -1)
    return tuple(values)  # type: ignore[return-value]


def _document_record(document: RagDocument) -> dict[str, Any]:
    return {
        "source_id": document.document_id,
        "source_file": str(document.path.resolve()),
        "metadata": copy.deepcopy(document.metadata),
        "content": copy.deepcopy(document.body),
    }


def _query_text(request: Mapping[str, Any], contract: Mapping[str, Any]) -> str:
    parts = [str(request.get("user_request", "")), str(request.get("arc", ""))]
    for node in contract.get("outline_nodes", []):
        if isinstance(node, dict):
            parts.extend((str(node.get("title", "")), str(node.get("content", ""))))
    for field_name in OUTLINE_CONSTRAINT_FIELDS:
        for item in contract.get(field_name, []):
            if isinstance(item, dict):
                parts.append(str(item.get("content", "")))
    return "\n".join(parts)


def _relevance_score(document: RagDocument, query: str) -> int:
    compact_query = re.sub(r"\s+", "", query).casefold()
    metadata = document.metadata
    candidates: list[str] = []
    for key in ("title", "entity", "character_id", "variant_id", "location_id"):
        value = metadata.get(key)
        if value:
            candidates.append(str(value))
    for key in ("character_ids", "location_ids", "event_tags"):
        value = metadata.get(key)
        if isinstance(value, list):
            candidates.extend(str(item) for item in value if item)
    score = 0
    for candidate in candidates:
        compact = re.sub(r"\s+", "", candidate).casefold()
        if compact and compact in compact_query:
            score += max(2, len(compact))
            continue
        chinese = "".join(re.findall(r"[\u4e00-\u9fff]", compact))
        if any(chinese[index:index + 2] in compact_query for index in range(max(0, len(chinese) - 1))):
            score += 1
    return score


def _select_relevant(documents: Sequence[RagDocument], query: str, limit: int) -> list[RagDocument]:
    ranked = sorted(
        ((-_relevance_score(document, query), str(document.path), document) for document in documents),
        key=lambda item: (item[0], item[1]),
    )
    relevant = [document for negative, _, document in ranked if negative < 0]
    return relevant[:limit]


def retrieve_planning_context(
    library_root: Path,
    index_root: Path,
    preparation: PlanningOutlinePreparation,
) -> dict[str, Any]:
    request = preparation.request
    story_id = str(request["story_id"])
    timeline_id = str(request["timeline_id"])
    query = _query_text(request, preparation.resolved_outline_contract)
    history_documents = _indexed_documents(
        library_root, index_root, story_id, timeline_id, "history", ("canon",)
    )
    current_coordinate = (int(request["volume"]), int(request["chapter"]), int(request.get("scene") or 0))
    previous = sorted(
        (document for document in history_documents if _coordinate(document) < current_coordinate),
        key=_coordinate,
    )[-3:]
    character_states = _indexed_documents(
        library_root, index_root, story_id, timeline_id, "character_state", ("active",)
    )
    world_states = _indexed_documents(
        library_root, index_root, story_id, timeline_id, "world_state", ("active",)
    )
    relevant_characters = _select_relevant(character_states, query, 8)
    current_world = sorted(world_states, key=lambda value: (str(value.metadata.get("updated_at", "")), str(value.path)))[-2:]
    canon = _select_relevant(
        _indexed_documents(library_root, index_root, story_id, timeline_id, "canon", ("canon", "active")),
        query,
        12,
    )
    feedback = _select_relevant(
        _indexed_documents(library_root, index_root, story_id, timeline_id, "feedback", ("active",)),
        query,
        5,
    )
    records = [*previous, *relevant_characters, *current_world, *canon, *feedback]
    source_index = [
        {
            "source_id": document.document_id,
            "source_file": str(document.path.resolve()),
            "document_type": document.metadata.get("document_type"),
            "story_id": document.metadata.get("story_id"),
            "timeline_id": document.metadata.get("timeline_id"),
            "status": document.metadata.get("status"),
            "version": document.metadata.get("version"),
        }
        for document in records
    ]
    if any(
        item["story_id"] != story_id or item["timeline_id"] != timeline_id
        for item in source_index
    ):
        raise PlanningPipelineError(
            "CROSS_STORY_RETRIEVAL", "retrieval", "检索上下文混入其他 story/timeline"
        )
    return {
        "retrieved_context": {
            "identity": {"story_id": story_id, "timeline_id": timeline_id},
            "current_state": {
                "characters": [_document_record(document) for document in relevant_characters],
                "world": [_document_record(document) for document in current_world],
            },
            "relevant_history": [_document_record(document) for document in previous],
            "canon_constraints": [_document_record(document) for document in canon],
            "relevant_feedback": [_document_record(document) for document in feedback],
            "source_index": source_index,
            "retrieval_limits": {
                "history_scenes": 3,
                "character_states": 8,
                "world_states": 2,
                "canon_documents": 12,
                "feedback_documents": 5,
            },
        }
    }


def _identity_from_request(request: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "story_id": request.get("story_id"),
        "timeline_id": request.get("timeline_id"),
        "arc": request.get("arc"),
        "volume": request.get("volume"),
        "chapter": request.get("chapter"),
        "scene": request.get("scene"),
    }


def build_ruler_input(
    preparation: PlanningOutlinePreparation,
    retrieved_context: Mapping[str, Any],
    ruler_modules: StageModuleSelection,
    style_modules: StageModuleSelection,
) -> dict[str, Any]:
    context = retrieved_context.get("retrieved_context")
    if not isinstance(context, dict):
        raise PlanningPipelineError("RULER_INPUT_INVALID", "ruler_input", "retrieved_context 缺失")
    contract = copy.deepcopy(preparation.resolved_outline_contract)
    if not contract.get("contract_id") or not isinstance(contract.get("outline_nodes"), list):
        raise PlanningPipelineError("RULER_INPUT_INVALID", "ruler_input", "resolved contract 缺少 ID 或节点")
    value = {
        "ruler_input": {
            "user_request": preparation.request.get("user_request"),
            "task_scope": copy.deepcopy(preparation.request),
            "story_identity": _identity_from_request(preparation.request),
            "outline_contract": contract,
            "current_state": copy.deepcopy(context.get("current_state", {})),
            "relevant_history": copy.deepcopy(context.get("relevant_history", [])),
            "canon_constraints": copy.deepcopy(context.get("canon_constraints", [])),
            "retrieved_rules": ruler_modules.summaries(),
            "style_requirements": style_modules.summaries(),
            "relevant_feedback": copy.deepcopy(context.get("relevant_feedback", [])),
            "provenance": {
                "resolved_contract_id": contract["contract_id"],
                "outline_stack": copy.deepcopy(contract.get("stack", [])),
                "retrieved_source_index": copy.deepcopy(context.get("source_index", [])),
                "ruler_module_ids": ruler_modules.document_ids,
                "style_module_ids": style_modules.document_ids,
                "raw_outline_files_supplied": False,
            },
        }
    }
    expected_identity = _identity_from_request(preparation.request)
    if value["ruler_input"]["outline_contract"].get("identity") != expected_identity:
        raise PlanningPipelineError("RULER_INPUT_INVALID", "ruler_input", "Outline identity 与 request 不一致")
    return value


def _parse_stage_output(value: Mapping[str, object] | str, root: str, stage: str) -> dict[str, Any]:
    try:
        parsed = yaml.safe_load(value) if isinstance(value, str) else copy.deepcopy(dict(value))
    except yaml.YAMLError as exc:
        code = "RULER_OUTPUT_INVALID" if stage == "ruler" else "JUDGMENT_OUTPUT_INVALID"
        raise PlanningPipelineError(code, stage, f"{stage} 输出不是合法 YAML") from exc
    if not isinstance(parsed, dict) or set(parsed) != {root} or not isinstance(parsed.get(root), dict):
        code = "RULER_OUTPUT_INVALID" if stage == "ruler" else "JUDGMENT_OUTPUT_INVALID"
        raise PlanningPipelineError(code, stage, f"{stage} 输出必须只包含根对象 {root}")
    return copy.deepcopy(parsed[root])


def _run_stage(
    executor: PlanningStageExecutor | None,
    *,
    stage: Literal["ruler", "judgment"],
    system_spec: str,
    payload: Mapping[str, object],
    output_schema: Mapping[str, object],
) -> dict[str, Any]:
    if executor is None:
        code = "RULER_EXECUTION_FAILED" if stage == "ruler" else "JUDGMENT_EXECUTION_FAILED"
        raise PlanningPipelineError(code, stage, "未配置真实 Planning stage executor", retryable=False)
    try:
        response = executor.run(stage, system_spec, payload, output_schema)
    except PlanningExecutorFailure as exc:
        if exc.kind == "workspace_violation":
            raise PlanningPipelineError("WORKSPACE_VIOLATION", stage, str(exc), retryable=exc.retryable) from exc
        code = "RULER_EXECUTION_FAILED" if stage == "ruler" else "JUDGMENT_EXECUTION_FAILED"
        raise PlanningPipelineError(code, stage, str(exc), retryable=exc.retryable) from exc
    except TimeoutError as exc:
        code = "RULER_EXECUTION_FAILED" if stage == "ruler" else "JUDGMENT_EXECUTION_FAILED"
        raise PlanningPipelineError(code, stage, f"{stage} executor timeout", retryable=True) from exc
    except Exception as exc:
        code = "RULER_EXECUTION_FAILED" if stage == "ruler" else "JUDGMENT_EXECUTION_FAILED"
        raise PlanningPipelineError(code, stage, f"{stage} executor failure: {type(exc).__name__}") from exc
    root = str(output_schema["root"])
    return _parse_stage_output(response, root, stage)


def run_ruler_stage(
    executor: PlanningStageExecutor | None,
    ruler_modules: StageModuleSelection,
    ruler_input: Mapping[str, Any],
) -> dict[str, Any]:
    return _run_stage(
        executor,
        stage="ruler",
        system_spec=ruler_modules.system_spec,
        payload=ruler_input,
        output_schema=ruler_modules.output_schema,
    )


def _constraint_ids(contract: Mapping[str, Any]) -> set[str]:
    result: set[str] = set()
    for field_name in OUTLINE_CONSTRAINT_FIELDS:
        for item in contract.get(field_name, []):
            if isinstance(item, dict) and item.get("constraint_id"):
                result.add(str(item["constraint_id"]))
    return result


def _source_constraint_ids(items: Any) -> set[str]:
    if not isinstance(items, list):
        return set()
    result = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        value = item.get("source_constraint_id") or item.get("constraint_id") or item.get("id")
        if value:
            result.add(str(value))
    return result


def _walk_keys(value: Any) -> set[str]:
    keys: set[str] = set()
    if isinstance(value, dict):
        for key, child in value.items():
            keys.add(str(key))
            keys.update(_walk_keys(child))
    elif isinstance(value, list):
        for child in value:
            keys.update(_walk_keys(child))
    return keys


def validate_execution_contract(
    execution_contract: Mapping[str, Any],
    planning_request: Mapping[str, Any],
    resolved_outline_contract: Mapping[str, Any],
) -> dict[str, Any]:
    errors: list[str] = []
    expected_identity = _identity_from_request(planning_request)
    identity = execution_contract.get("identity")
    if not isinstance(identity, dict):
        errors.append("identity 必须是映射")
    else:
        for key, value in expected_identity.items():
            if identity.get(key) != value:
                errors.append(f"identity.{key} 与 Planning Request 不一致")
    for field_name in ("task", "source_resolution", "continuity_limits", "downstream_requirements"):
        if not isinstance(execution_contract.get(field_name), dict):
            errors.append(f"{field_name} 必须是映射")
    for field_name in EXECUTION_LIST_FIELDS:
        if not isinstance(execution_contract.get(field_name), list):
            errors.append(f"{field_name} 必须是列表")
    forbidden_keys = _walk_keys(execution_contract) & RULER_FORBIDDEN_KEYS
    if forbidden_keys:
        errors.append(f"Ruler 越过职责输出 Judgment 字段: {sorted(forbidden_keys)}")
    if execution_contract.get("blocking_unknowns"):
        errors.append("Ruler 报告 blocking_unknowns，必须停止在 Judgment 前")

    binding = execution_contract.get("outline_binding")
    if not isinstance(binding, dict):
        errors.append("outline_binding 必须是映射")
        binding = {}
    if binding.get("resolved_contract_id") != resolved_outline_contract.get("contract_id"):
        errors.append("outline_binding.resolved_contract_id 不匹配")
    expected_sources = {
        (str(item.get("document_key")), str(item.get("outline_level")), str(item.get("path")), str(item.get("version")))
        for item in resolved_outline_contract.get("stack", []) if isinstance(item, dict)
    }
    actual_sources = {
        (str(item.get("document_key")), str(item.get("outline_level")), str(item.get("path")), str(item.get("version")))
        for item in binding.get("stack_sources", []) if isinstance(item, dict)
    }
    if actual_sources != expected_sources:
        errors.append("outline_binding.stack_sources 未完整绑定当前 Stack")
    if any(
        item.get("status") in {"draft", "deprecated", "archived"}
        for item in binding.get("stack_sources", []) if isinstance(item, dict)
    ):
        errors.append("outline_binding 含非 active Outline 来源")

    expected_constraints = _constraint_ids(resolved_outline_contract)
    inherited = {str(value) for value in binding.get("inherited_constraint_ids", [])}
    if inherited != expected_constraints:
        errors.append("inherited_constraint_ids 未完整保留 resolved constraints")
    expected_nodes = {
        str(item["node_id"]): item
        for item in resolved_outline_contract.get("outline_nodes", [])
        if isinstance(item, dict) and item.get("scope") == "chapter" and item.get("node_id")
    }
    chapter_node_ids = [str(value) for value in binding.get("chapter_node_ids", [])]
    if len(chapter_node_ids) != len(set(chapter_node_ids)) or set(chapter_node_ids) != set(expected_nodes):
        errors.append("chapter_node_ids 未一一覆盖当前 chapter nodes")
    chapter_nodes = binding.get("chapter_nodes", [])
    if not isinstance(chapter_nodes, list) or {
        str(item.get("node_id")) for item in chapter_nodes if isinstance(item, dict)
    } != set(expected_nodes):
        errors.append("outline_binding.chapter_nodes 未保留章节节点")
    coverage = binding.get("coverage", [])
    coverage_rows = [item for item in coverage if isinstance(item, dict)] if isinstance(coverage, list) else []
    for node_id, node in expected_nodes.items():
        matches = [row for row in coverage_rows if str(row.get("outline_node_id")) == node_id]
        if len(matches) != 1:
            errors.append(f"chapter node coverage 必须唯一: {node_id}")
            continue
        trace = matches[0].get("source_trace")
        if not isinstance(trace, list) or not trace:
            errors.append(f"chapter node coverage 缺少 source_trace: {node_id}")
        elif any(
            (str(item.get("document_key")), str(item.get("outline_level")), str(item.get("path")), str(item.get("version")))
            not in expected_sources
            for item in trace if isinstance(item, dict)
        ):
            errors.append(f"chapter node source_trace 不属于当前 Stack: {node_id}")

    must_not_expected = {
        str(item["constraint_id"]) for item in resolved_outline_contract.get("must_not_happen", [])
        if isinstance(item, dict) and item.get("constraint_id")
    }
    forbidden_expected = {
        str(item["constraint_id"]) for item in resolved_outline_contract.get("forbidden_reveals", [])
        if isinstance(item, dict) and item.get("constraint_id")
    }
    if not must_not_expected <= _source_constraint_ids(execution_contract.get("must_not_happen")):
        errors.append("must_not_happen 未完整继承")
    if not forbidden_expected <= _source_constraint_ids(execution_contract.get("forbidden_reveals")):
        errors.append("forbidden_reveals 未完整继承")
    hard_override_ids = {
        str(item.get("override_id")) for item in resolved_outline_contract.get("override_log", [])
        if isinstance(item, dict) and item.get("override_strength") == "hard"
    }
    if not hard_override_ids <= {str(value) for value in binding.get("hard_override_ids", [])}:
        errors.append("hard override 未完整记录")
    if _source_constraint_ids(execution_contract.get("must_happen")) & _source_constraint_ids(
        execution_contract.get("must_not_happen")
    ):
        errors.append("同一节点/约束同时进入 must_happen 与 must_not_happen")

    if errors:
        code = "RULER_NODE_COVERAGE_INCOMPLETE" if any("coverage" in error or "chapter_node" in error for error in errors) else "RULER_OUTPUT_INVALID"
        raise PlanningPipelineError(
            code,
            "execution_contract_validation",
            "execution_contract 校验失败",
            source_ids=sorted(expected_nodes),
            details={"errors": errors},
        )
    return {
        "valid": True,
        "chapter_node_count": len(expected_nodes),
        "constraint_count": len(expected_constraints),
        "stack_source_count": len(expected_sources),
    }


def _find_first(value: Any, keys: Sequence[str]) -> Any:
    if isinstance(value, dict):
        for key in keys:
            if value.get(key) not in (None, "", [], {}):
                return copy.deepcopy(value[key])
        for child in value.values():
            found = _find_first(child, keys)
            if found not in (None, "", [], {}):
                return found
    elif isinstance(value, list):
        for child in value:
            found = _find_first(child, keys)
            if found not in (None, "", [], {}):
                return found
    return None


def build_writing_context(
    planning_request: Mapping[str, Any],
    execution_contract: Mapping[str, Any],
    retrieved_context: Mapping[str, Any],
) -> dict[str, Any]:
    context = retrieved_context.get("retrieved_context")
    if not isinstance(context, dict):
        raise PlanningPipelineError("JUDGMENT_INPUT_INVALID", "writing_context", "retrieved_context 缺失")
    histories = context.get("relevant_history", [])
    previous = copy.deepcopy(histories[-1]) if isinstance(histories, list) and histories else None
    current_state = copy.deepcopy(context.get("current_state", {}))
    characters = current_state.get("characters", []) if isinstance(current_state, dict) else []
    participants = [
        item.get("metadata", {}).get("character_id")
        for item in characters if isinstance(item, dict) and isinstance(item.get("metadata"), dict)
        and item.get("metadata", {}).get("character_id")
    ]
    required_outline = {
        key: copy.deepcopy(execution_contract.get(key))
        for key in (
            "must_happen",
            "must_preserve",
            "must_not_happen",
            "forbidden_reveals",
            "outline_binding",
            "downstream_requirements",
        )
    }
    value = {
        "writing_context": {
            "identity": _identity_from_request(planning_request),
            "task": copy.deepcopy(execution_contract.get("task", {})),
            "immediate_previous_scene": previous,
            "current_location": _find_first(current_state, ("current_location", "location", "current_position")),
            "current_time": _find_first(current_state, ("current_time", "timeline_position", "effective_at", "time")),
            "pov": _find_first(execution_contract, ("pov", "viewpoint")),
            "participants": participants,
            "character_states": characters,
            "relevant_relationships": _find_first(current_state, ("relationships", "relationship_state")) or [],
            "active_conflicts": _find_first(current_state, ("active_conflicts", "unresolved_conflicts")) or [],
            "unresolved_foreshadowing": _find_first(current_state, ("active_foreshadowing", "unresolved_foreshadowing")) or [],
            "required_outline": required_outline,
            "relevant_canon": copy.deepcopy(context.get("canon_constraints", [])),
            "recurring_details": _find_first(context.get("canon_constraints", []), ("recurring_details", "motifs")) or [],
            "dialogue_patterns": _find_first(context.get("canon_constraints", []), ("speech_patterns", "dialogue_patterns")) or [],
            "style_parameters": copy.deepcopy(execution_contract.get("active_style_rules", [])),
            "source_index": copy.deepcopy(context.get("source_index", [])),
        }
    }
    if "outline_contract" in _walk_keys(value["writing_context"]):
        raise PlanningPipelineError("JUDGMENT_INPUT_INVALID", "writing_context", "writing_context 重新注入原始 Outline")
    return value


def _outline_contract_summary(contract: Mapping[str, Any]) -> dict[str, Any]:
    constraints: list[dict[str, Any]] = []
    for field_name in OUTLINE_CONSTRAINT_FIELDS:
        for item in contract.get(field_name, []):
            if not isinstance(item, dict):
                continue
            constraints.append({
                "constraint_id": item.get("constraint_id"),
                "kind": field_name,
                "content": item.get("content"),
                "scope": item.get("scope"),
                "strength": item.get("strength"),
                "source_trace": copy.deepcopy(item.get("source_trace", [])),
            })
    return {
        "contract_id": contract.get("contract_id"),
        "identity": copy.deepcopy(contract.get("identity")),
        "stack": copy.deepcopy(contract.get("stack", [])),
        "constraints": constraints,
        "chapter_nodes": [
            copy.deepcopy(item) for item in contract.get("outline_nodes", [])
            if isinstance(item, dict) and item.get("scope") == "chapter"
        ],
        "override_log": copy.deepcopy(contract.get("override_log", [])),
    }


def build_judgment_input(
    planning_request: Mapping[str, Any],
    execution_contract: Mapping[str, Any],
    writing_context: Mapping[str, Any],
    resolved_outline_contract: Mapping[str, Any],
    judgment_modules: StageModuleSelection,
) -> dict[str, Any]:
    context = writing_context.get("writing_context")
    if not isinstance(context, dict):
        raise PlanningPipelineError("JUDGMENT_INPUT_INVALID", "judgment_input", "writing_context 缺失")
    return {
        "judgment_input": {
            "execution_contract": copy.deepcopy(execution_contract),
            "writing_context": copy.deepcopy(context),
            "outline_contract_summary": _outline_contract_summary(resolved_outline_contract),
            "target_length": planning_request.get("target_length"),
            "scene_types": copy.deepcopy(planning_request.get("scene_types", [])),
            "judgment_spec": judgment_modules.summaries(),
            "provenance": {
                "resolved_contract_id": resolved_outline_contract.get("contract_id"),
                "execution_contract_binding": execution_contract.get("outline_binding", {}).get("resolved_contract_id"),
                "judgment_module_ids": judgment_modules.document_ids,
                "raw_outline_files_supplied": False,
            },
        }
    }


def run_judgment_stage(
    executor: PlanningStageExecutor | None,
    judgment_modules: StageModuleSelection,
    judgment_input: Mapping[str, Any],
    *,
    execution_contract: Mapping[str, Any] | None = None,
    resolved_outline_contract: Mapping[str, Any] | None = None,
    task_id: str = "unknown",
    artifacts_root: Path | None = None,
) -> dict[str, Any]:
    if executor is None:
        raise PlanningPipelineError("JUDGMENT_EXECUTION_FAILED", "judgment", "未配置真实 Planning stage executor")
    expected_ids = expected_outline_node_ids(resolved_outline_contract or {})
    evidence_root = _ensure_child(artifacts_root, artifacts_root, "judgment evidence") if artifacts_root else None
    if evidence_root:
        evidence_root.mkdir(parents=True, exist_ok=True)

    def save_text(name: str, value: str) -> None:
        if evidence_root:
            (evidence_root / name).write_text(value, encoding="utf-8")

    def save_yaml(name: str, value: Mapping[str, Any]) -> None:
        if evidence_root:
            _dump_yaml(evidence_root / name, value)

    def call(stage: str, payload: Mapping[str, Any]) -> Mapping[str, object] | str:
        try:
            return executor.run(stage, judgment_modules.system_spec, payload, judgment_modules.output_schema)
        except PlanningExecutorFailure as exc:
            code = "WORKSPACE_VIOLATION" if exc.kind == "workspace_violation" else "JUDGMENT_EXECUTION_FAILED"
            raise PlanningPipelineError(code, stage, str(exc), retryable=exc.retryable) from exc
        except TimeoutError as exc:
            raise PlanningPipelineError("JUDGMENT_EXECUTION_FAILED", stage, f"{stage} executor timeout", retryable=True) from exc
        except Exception as exc:
            raise PlanningPipelineError("JUDGMENT_EXECUTION_FAILED", stage, f"{stage} executor failure: {type(exc).__name__}") from exc

    response = call("judgment", judgment_input)
    exact_raw = str(getattr(executor, "last_response_text", "")) or raw_response_text(response)
    save_text("raw-response-attempt-01.json", exact_raw)
    attempt_one_plan: dict[str, Any] | None = None
    issues: list[dict[str, Any]] = []
    try:
        parsed = parse_response(response)
        save_yaml("parsed-response-attempt-01.yaml", {"generation_plan": parsed})
        attempt_one_plan, canonical_report = canonicalize_generation_plan(parsed, expected_ids)
        save_yaml("canonicalization-report-attempt-01.yaml", {"canonicalization_report": canonical_report})
        contract_issues = collect_contract_issues(attempt_one_plan)
        issues.extend(issue.as_dict() for issue in contract_issues)
        if not contract_issues and execution_contract is not None and resolved_outline_contract is not None:
            try:
                validate_generation_plan(attempt_one_plan, execution_contract, resolved_outline_contract)
            except PlanningPipelineError as exc:
                issues.extend({
                    "code": exc.code,
                    "path": "generation_plan",
                    "message": message,
                    "repairable": exc.code == "JUDGMENT_OUTPUT_INVALID",
                } for message in exc.details.get("errors", [str(exc)]))
    except JudgmentCanonicalizationError as exc:
        issues.append(exc.issue.as_dict())
    save_yaml("validation-report-attempt-01.yaml", {
        "validation_report": {
            "judgment_contract_version": JUDGMENT_CONTRACT_VERSION,
            "valid": not issues,
            "attempt": 1,
            "errors": issues,
        }
    })
    if not issues and attempt_one_plan is not None:
        return attempt_one_plan

    can_repair = bool(getattr(executor, "supports_judgment_repair", False))
    repairable = bool(issues) and all(bool(issue.get("repairable")) for issue in issues)
    if not can_repair or not repairable:
        first = issues[0] if issues else {"code": "JUDGMENT_OUTPUT_INVALID", "path": "$", "message": "unknown"}
        legacy_code = {
            "JUDGMENT_OUTPUT_PARSE_FAILED": "JUDGMENT_OUTPUT_INVALID",
            "JUDGMENT_OUTPUT_COVERAGE_MISSING_NODE": "JUDGMENT_NODE_COVERAGE_INCOMPLETE",
        }.get(str(first["code"]), str(first["code"]))
        raise PlanningPipelineError(
            legacy_code, "generation_plan_validation", "Judgment 输出合同校验失败",
            retryable=False, source_ids=expected_ids,
            details={"task_id": task_id, "attempt": 1, "path": first.get("path"), "errors": issues},
        )

    repair_paths = [str(issue.get("path")) for issue in issues]
    repair_input = {
        "repair_input": {
            "stage": "judgment_output_repair",
            "task_id": task_id,
            "attempt": 2,
            "judgment_contract": contract_facts(),
            "validation_errors": issues,
            "original_response": exact_raw,
            "canonical_attempt_01": attempt_one_plan,
            "invariants": build_invariant_snapshot(attempt_one_plan) if attempt_one_plan else None,
            "repair_constraints": [
                "Only change validator-reported paths, wrapper fields, or derived count fields.",
                "Do not delete, reorder, merge, split, reprioritize, or reinterpret scenes or nodes.",
                "Do not map an illegal enum by guess; choose only from the supplied contract while preserving intent.",
                "Return exactly one generation_plan root object and no explanation.",
            ],
        }
    }
    save_yaml("repair-request-attempt-02.yaml", repair_input)
    repaired_response = call("judgment_output_repair", repair_input)
    repaired_raw = str(getattr(executor, "last_response_text", "")) or raw_response_text(repaired_response)
    save_text("raw-response-attempt-02.json", repaired_raw)
    repair_issues: list[dict[str, Any]] = []
    repaired_plan: dict[str, Any] | None = None
    drift: dict[str, Any] = {"semantic_drift": False}
    try:
        repaired_parsed = parse_response(repaired_response)
        save_yaml("parsed-response-attempt-02.yaml", {"generation_plan": repaired_parsed})
        repaired_plan, repaired_report = canonicalize_generation_plan(repaired_parsed, expected_ids)
        save_yaml("canonicalization-report-attempt-02.yaml", {"canonicalization_report": repaired_report})
        repair_issues.extend(issue.as_dict() for issue in collect_contract_issues(repaired_plan))
        if not repair_issues and execution_contract is not None and resolved_outline_contract is not None:
            try:
                validate_generation_plan(repaired_plan, execution_contract, resolved_outline_contract)
            except PlanningPipelineError as exc:
                repair_issues.extend({
                    "code": exc.code, "path": "generation_plan", "message": message, "repairable": False,
                } for message in exc.details.get("errors", [str(exc)]))
        if attempt_one_plan is not None:
            drift = invariant_diff(attempt_one_plan, repaired_plan, repair_paths)
            if drift.get("semantic_drift"):
                repair_issues.append({
                    "code": "JUDGMENT_OUTPUT_SEMANTIC_DRIFT", "path": "$",
                    "message": "repair 修改了非报错语义不变量", "repairable": False,
                })
    except JudgmentCanonicalizationError as exc:
        repair_issues.append(exc.issue.as_dict())
    save_yaml("judgment-invariant-diff.yaml", {"judgment_invariant_diff": drift})
    save_yaml("validation-report-attempt-02.yaml", {
        "validation_report": {
            "judgment_contract_version": JUDGMENT_CONTRACT_VERSION,
            "valid": not repair_issues,
            "attempt": 2,
            "errors": repair_issues,
        }
    })
    if repair_issues or repaired_plan is None:
        raise PlanningPipelineError(
            "JUDGMENT_OUTPUT_REPAIR_FAILED", "generation_plan_validation", "Judgment 一次受限 repair 后仍不合法",
            retryable=False, source_ids=expected_ids,
            details={"task_id": task_id, "attempt": 2, "path": repair_issues[0].get("path") if repair_issues else "$", "errors": repair_issues},
        )
    save_yaml("repair-summary-attempt-02.yaml", {
        "repair_summary": {"status": "validated", "changed_paths": repair_paths, "semantic_drift": False}
    })
    return repaired_plan


def _flatten_plan_nodes(plan: Mapping[str, Any]) -> list[dict[str, Any]]:
    nodes: list[dict[str, Any]] = []
    for scene in plan.get("scenes", []):
        if not isinstance(scene, dict):
            continue
        for node in scene.get("nodes", []):
            if isinstance(node, dict):
                nodes.append(node)
    return nodes


def validate_generation_plan(
    generation_plan: Mapping[str, Any],
    execution_contract: Mapping[str, Any],
    resolved_outline_contract: Mapping[str, Any],
) -> dict[str, Any]:
    contract_issues = collect_contract_issues(generation_plan)
    errors: list[str] = [f"{issue.path}: {issue.message}" for issue in contract_issues]
    for section in GENERATION_REQUIRED_SECTIONS:
        value = generation_plan.get(section)
        if section in {"chapter_core", "global_budget", "outline_coverage"}:
            if not isinstance(value, dict):
                errors.append(f"{section} 必须是映射")
        elif not isinstance(value, list):
            errors.append(f"{section} 必须是列表")
    chapter_core = generation_plan.get("chapter_core", {})
    if isinstance(chapter_core, dict):
        for field_name in (
            "chapter_goal", "dramatic_question", "emotional_center", "information_center",
            "primary_character_change", "required_end_state",
        ):
            if chapter_core.get(field_name) in (None, ""):
                errors.append(f"chapter_core.{field_name} 不能为空")
    expected_nodes = {
        str(item["node_id"]): item
        for item in resolved_outline_contract.get("outline_nodes", [])
        if isinstance(item, dict) and item.get("scope") == "chapter" and item.get("node_id")
    }
    coverage = generation_plan.get("outline_coverage", {})
    coverage_rows = coverage.get("nodes", []) if isinstance(coverage, dict) else []
    rows = [row for row in coverage_rows if isinstance(row, dict)] if isinstance(coverage_rows, list) else []
    covered_ids = [str(row.get("outline_node_id")) for row in rows]
    if len(covered_ids) != len(set(covered_ids)) or set(covered_ids) != set(expected_nodes):
        errors.append("generation_plan outline coverage 不是一对一完整覆盖")
    if isinstance(coverage, dict):
        if coverage.get("expected_node_count") != len(expected_nodes):
            errors.append("outline_coverage.expected_node_count 不正确")
        if coverage.get("covered_node_count") != len(expected_nodes):
            errors.append("outline_coverage.covered_node_count 不正确")
    execution_rows = execution_contract.get("outline_binding", {}).get("coverage", [])
    dispositions = {
        str(row.get("outline_node_id")): str(row.get("ruler_disposition", ""))
        for row in execution_rows if isinstance(row, dict)
    } if isinstance(execution_rows, list) else {}
    allowed_dispositions = set(DISPOSITION_ENUM)
    for row in rows:
        node_id = str(row.get("outline_node_id"))
        disposition = row.get("disposition")
        if disposition not in allowed_dispositions:
            errors.append(f"非法 disposition: {node_id}/{disposition}")
        if disposition == "merged" and not row.get("merge_target"):
            errors.append(f"merged node 缺少 merge_target: {node_id}")
        if disposition == "compressed" and not row.get("required_effect"):
            errors.append(f"compressed node 缺少 required_effect: {node_id}")
        if disposition in {"deleted", "deferred"} and dispositions.get(node_id) not in {"delete_allowed", "defer_allowed"}:
            errors.append(f"节点未经 Ruler 允许被 {disposition}: {node_id}")
        trace = row.get("source_trace")
        if not isinstance(trace, list) or not trace:
            errors.append(f"coverage 缺少 source_trace: {node_id}")

    scenes = generation_plan.get("scenes", [])
    scene_order = generation_plan.get("scene_order", [])
    scene_ids = [str(scene.get("scene_id")) for scene in scenes if isinstance(scene, dict)] if isinstance(scenes, list) else []
    if len(scene_ids) != len(set(scene_ids)) or scene_ids != [str(value) for value in scene_order]:
        errors.append("scene_order 与 scenes 不一致或 scene_id 重复")
    plan_nodes = _flatten_plan_nodes(generation_plan)
    plan_node_ids = [str(node.get("node_id")) for node in plan_nodes]
    if len(plan_node_ids) != len(set(plan_node_ids)):
        errors.append("generation_plan node_id 重复")
    plan_source_ids = {str(node.get("source_event_id")) for node in plan_nodes if node.get("source_event_id")}
    if not set(expected_nodes) <= plan_source_ids:
        errors.append("scenes.nodes 未引用全部 chapter nodes")
    for row in rows:
        planned = {str(value) for value in row.get("plan_node_ids", [])}
        if not planned or not planned <= set(plan_node_ids):
            errors.append(f"coverage.plan_node_ids 无效: {row.get('outline_node_id')}")
    for node in plan_nodes:
        if node.get("importance") not in {"S", "A", "B", "C"}:
            errors.append(f"plan node importance 无效: {node.get('node_id')}")
        if node.get("treatment") not in set(TREATMENT_ENUM):
            errors.append(f"plan node treatment 无效: {node.get('node_id')}/{node.get('treatment')}")
        if not node.get("judgment_basis"):
            errors.append(f"plan node 缺少 judgment_basis: {node.get('node_id')}")
        if not isinstance(node.get("relative_weight"), (int, float)):
            errors.append(f"plan node relative_weight 必须是数值: {node.get('node_id')}")

    if expected_nodes:
        importances = {node.get("importance") for node in plan_nodes}
        treatments = {node.get("treatment") for node in plan_nodes}
        weights = {node.get("relative_weight") for node in plan_nodes}
        budgets = {(node.get("max_sentences"), node.get("max_paragraphs")) for node in plan_nodes}
        if len(importances) < 2:
            errors.append("importance 全部相同")
        if len(treatments) < 2:
            errors.append("treatment 全部相同")
        if len(weights) < 2:
            errors.append("relative_weight 全部相同")
        if len(budgets) < 2:
            errors.append("max_sentences/max_paragraphs 被机械平均分配")
        if not ({"S", "A"} & importances):
            errors.append("缺少核心/高优先级节点")
        if not any(
            node.get("treatment") in {"compress", "merge"} for node in plan_nodes
        ) and not any(row.get("disposition") in {"compressed", "merged"} for row in rows):
            errors.append("缺少压缩或合并节点")

    if errors:
        if any("coverage" in error or "chapter nodes" in error for error in errors):
            code = "JUDGMENT_NODE_COVERAGE_INCOMPLETE"
        elif any(
            marker in error for error in errors
            for marker in ("全部相同", "机械平均", "核心/高优先级", "压缩或合并")
        ):
            code = "JUDGMENT_AVERAGE_WEIGHTING"
        else:
            code = "JUDGMENT_OUTPUT_INVALID"
        raise PlanningPipelineError(
            code,
            "generation_plan_validation",
            "generation_plan 校验失败",
            source_ids=sorted(expected_nodes),
            details={
                "errors": errors,
                "structured_errors": [issue.as_dict() for issue in contract_issues],
                "judgment_contract_version": JUDGMENT_CONTRACT_VERSION,
            },
        )
    return {
        "valid": True,
        "expected_node_count": len(expected_nodes),
        "covered_node_count": len(rows),
        "scene_count": len(scene_ids),
        "importance_levels": sorted({str(node.get("importance")) for node in plan_nodes}),
        "treatments": sorted({str(node.get("treatment")) for node in plan_nodes}),
        "relative_weights": sorted({float(node["relative_weight"]) for node in plan_nodes}),
        "no_average": True,
        "judgment_contract_version": JUDGMENT_CONTRACT_VERSION,
    }


def snapshot_persistent_state(library_root: Path, index_root: Path, story_id: str) -> PersistentStateSnapshot:
    # The caller-supplied library root is the production authorization boundary.
    # Test/isolated production-like libraries may intentionally live outside this
    # checkout, so the global outline workspace guard must not replace that local
    # boundary here.
    root = story_root(library_root.resolve(), story_id).resolve()
    files: dict[str, dict[str, Any]] = {}
    for dirname in PROTECTED_STORY_DIRS:
        directory = (root / dirname).resolve()
        try:
            directory.relative_to(root)
        except ValueError as exc:
            raise PlanningPipelineError("WORKSPACE_VIOLATION", "workspace", f"正式资料目录越界: {directory}") from exc
        if not directory.exists():
            continue
        for path in sorted(directory.rglob("*")):
            if path.is_file():
                actual = path.resolve()
                try:
                    actual.relative_to(directory)
                except ValueError as exc:
                    raise PlanningPipelineError("WORKSPACE_VIOLATION", "workspace", f"正式资料文件越界: {actual}") from exc
                files[actual.relative_to(root).as_posix()] = {
                    "bytes": actual.stat().st_size,
                    "sha256": hashlib.sha256(actual.read_bytes()).hexdigest(),
                }
    databases: dict[str, dict[str, Any]] = {}
    for path in (
        index_root / "shared.db",
        story_index_path(index_root, story_id),
    ):
        actual = path.resolve()
        try:
            actual.relative_to(index_root.resolve())
        except ValueError as exc:
            raise PlanningPipelineError("WORKSPACE_VIOLATION", "workspace", f"索引文件越界: {actual}") from exc
        if actual.is_file():
            databases[str(actual)] = {
                "bytes": actual.stat().st_size,
                "sha256": hashlib.sha256(actual.read_bytes()).hexdigest(),
            }
    digest = _stable_hash({"files": files, "databases": databases})
    return PersistentStateSnapshot(files, databases, digest)


def _runtime_wrapper(
    artifact_type: str,
    request: Mapping[str, Any],
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "metadata": {
            "status": "runtime",
            "document_type": "runtime_artifact",
            "artifact_type": artifact_type,
            "task_id": request.get("request_id"),
            "story_id": request.get("story_id"),
            "timeline_id": request.get("timeline_id"),
            "volume": request.get("volume"),
            "chapter": request.get("chapter"),
            "scene": request.get("scene"),
        },
        **copy.deepcopy(dict(payload)),
    }


def _dump_yaml(path: Path, value: Mapping[str, Any]) -> None:
    path.write_text(
        yaml.safe_dump(dict(value), allow_unicode=True, sort_keys=False, width=120),
        encoding="utf-8",
    )


def write_planning_runtime(
    library_root: Path,
    planning_result: Mapping[str, Any],
) -> Path:
    result = planning_result.get("planning_result")
    if not isinstance(result, dict):
        raise PlanningPipelineError("FORBIDDEN_PERSISTENT_WRITE", "runtime", "planning_result 缺失")
    request = result.get("task_identity")
    if not isinstance(request, dict):
        raise PlanningPipelineError("FORBIDDEN_PERSISTENT_WRITE", "runtime", "task_identity 缺失")
    story_id = str(request.get("story_id", ""))
    runtime_root = _ensure_child(story_runtime_root(library_root, story_id), story_root(library_root, story_id), "runtime")
    target = _ensure_child(planning_current_task_root(library_root, story_id), runtime_root, "current-task")
    runtime_root.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    staging = _ensure_child(runtime_root / f".planning-{token}", runtime_root, "runtime staging")
    staging.mkdir()
    artifacts = {
        "planning-request.yaml": {"planning_request": request},
        "outline-stack.yaml": {"outline_stack": result["outline_stack"]},
        "resolved-outline-contract.yaml": {"resolved_outline_contract": result["resolved_outline_contract"]},
        "retrieved-context.yaml": {"retrieved_context": result["retrieved_context"]},
        "ruler-input.yaml": {"ruler_input": result["ruler_input"]},
        "execution-contract.yaml": {"execution_contract": result["execution_contract"]},
        "writing-context.yaml": {"writing_context": result["writing_context"]},
        "judgment-input.yaml": {"judgment_input": result["judgment_input"]},
        "generation-plan.yaml": {"generation_plan": result["generation_plan"]},
        "planning-validation.yaml": {"planning_validation": result["validation"]},
    }
    archived: Path | None = None
    try:
        for filename in PLANNING_ARTIFACT_FILES:
            artifact_type = filename.removesuffix(".yaml").replace("-", "_")
            _dump_yaml(staging / filename, _runtime_wrapper(artifact_type, request, artifacts[filename]))
        for filename in PLANNING_ARTIFACT_FILES:
            yaml.safe_load((staging / filename).read_text(encoding="utf-8"))
        if target.exists():
            completed = _ensure_child(runtime_root / "completed", runtime_root, "runtime completed")
            completed.mkdir(exist_ok=True)
            archive_name = str(request.get("request_id") or "planning")
            archived = _ensure_child(completed / archive_name, completed, "runtime archive")
            if archived.exists():
                archived = _ensure_child(completed / f"{archive_name}-{token[:8]}", completed, "runtime archive")
            os.replace(target, archived)
        os.replace(staging, target)
    except Exception:
        if target.exists() and archived is not None and archived.exists():
            shutil.rmtree(target)
        if archived is not None and archived.exists() and not target.exists():
            os.replace(archived, target)
        if staging.exists():
            shutil.rmtree(staging)
        raise
    return target


def _executor_provenance(executor: PlanningStageExecutor) -> dict[str, Any]:
    return {
        "backend": str(getattr(executor, "backend_name", type(executor).__name__)),
        "deterministic_test_backend": bool(getattr(executor, "is_test_backend", False)),
        "real_stage_execution": not bool(getattr(executor, "is_test_backend", False)),
    }


def run_planning_pipeline(
    library_root: Path,
    index_root: Path,
    planning_request: Mapping[str, Any],
    *,
    executor: PlanningStageExecutor | None,
    write_runtime: bool = False,
    dry_run: bool = False,
    workspace_root: Path | None = None,
) -> dict[str, Any]:
    if dry_run:
        return {
            "planning_dry_run": inspect_planning_pipeline(
                library_root,
                index_root,
                planning_request,
                workspace_root=workspace_root,
            )["planning_inspection"]
        }
    request = dict(planning_request)
    before = snapshot_persistent_state(library_root, index_root, str(request["story_id"]))
    preparation = prepare_outline_for_planning(
        library_root,
        index_root,
        request,
        workspace_root=workspace_root,
    )
    ruler_modules = select_active_modules(
        library_root, story_id=str(request["story_id"]), timeline_id=str(request["timeline_id"]), module_type="rule"
    )
    style_modules = select_active_modules(
        library_root, story_id=str(request["story_id"]), timeline_id=str(request["timeline_id"]), module_type="style_audit"
    )
    retrieved = retrieve_planning_context(library_root, index_root, preparation)
    ruler_input_wrapper = build_ruler_input(preparation, retrieved, ruler_modules, style_modules)
    execution_contract = run_ruler_stage(executor, ruler_modules, ruler_input_wrapper)
    execution_validation = validate_execution_contract(
        execution_contract, request, preparation.resolved_outline_contract
    )
    writing_context_wrapper = build_writing_context(request, execution_contract, retrieved)
    judgment_modules = select_active_modules(
        library_root, story_id=str(request["story_id"]), timeline_id=str(request["timeline_id"]), module_type="judgment_spec"
    )
    judgment_input_wrapper = build_judgment_input(
        request,
        execution_contract,
        writing_context_wrapper,
        preparation.resolved_outline_contract,
        judgment_modules,
    )
    judgment_evidence_root: Path | None = None
    if write_runtime and executor is not None and not bool(getattr(executor, "is_test_backend", False)):
        runtime_root = _ensure_child(
            story_runtime_root(library_root, str(request["story_id"])),
            story_root(library_root, str(request["story_id"])),
            "runtime",
        )
        judgment_evidence_root = _ensure_child(
            runtime_root / "attempts" / str(request.get("request_id") or "planning") / "judgment",
            runtime_root,
            "judgment evidence",
        )
    generation_plan = run_judgment_stage(
        executor,
        judgment_modules,
        judgment_input_wrapper,
        execution_contract=execution_contract,
        resolved_outline_contract=preparation.resolved_outline_contract,
        task_id=str(request.get("request_id") or "planning"),
        artifacts_root=judgment_evidence_root,
    )
    generation_validation = validate_generation_plan(
        generation_plan, execution_contract, preparation.resolved_outline_contract
    )
    after = snapshot_persistent_state(library_root, index_root, str(request["story_id"]))
    if before.digest != after.digest:
        raise PlanningPipelineError(
            "FORBIDDEN_PERSISTENT_WRITE",
            "persistence_guard",
            "Planning stage 修改了正式资料或索引",
            details={"before": before.digest, "after": after.digest},
        )
    provenance = {
        "outline_contract_id": preparation.resolved_outline_contract["contract_id"],
        "ruler_module_ids": ruler_modules.document_ids,
        "judgment_module_ids": judgment_modules.document_ids,
        "style_module_ids": style_modules.document_ids,
        "executor": _executor_provenance(executor),
    }
    validation = {
        "status": "passed",
        "stage_order": list(PLANNING_STAGE_ORDER),
        "execution_contract": execution_validation,
        "generation_plan": generation_validation,
        "persistent_state_before": before.as_dict(),
        "persistent_state_after": after.as_dict(),
        "next_stage": "generator",
        "generator_executed": False,
        "stop_reason": "STOP_BEFORE_GENERATOR",
        "provenance": provenance,
    }
    result = {
        "planning_result": {
            "task_identity": request,
            "outline_stack": preparation.stack_value,
            "resolved_outline_contract": preparation.resolved_outline_contract,
            "retrieved_context": retrieved["retrieved_context"],
            "ruler_input": ruler_input_wrapper["ruler_input"],
            "execution_contract": execution_contract,
            "writing_context": writing_context_wrapper["writing_context"],
            "judgment_input": judgment_input_wrapper["judgment_input"],
            "generation_plan": generation_plan,
            "validation": validation,
            "provenance": provenance,
            "next_stage": "generator",
            "generator_executed": False,
        }
    }
    if write_runtime:
        runtime_path = write_planning_runtime(library_root, result)
        result["planning_result"]["runtime_path"] = str(runtime_path)
    return result


def inspect_planning_pipeline(
    library_root: Path,
    index_root: Path,
    planning_request: Mapping[str, Any],
    *,
    workspace_root: Path | None = None,
) -> dict[str, Any]:
    preparation = prepare_outline_for_planning(
        library_root,
        index_root,
        planning_request,
        workspace_root=workspace_root,
    )
    request = preparation.request
    ruler = select_active_modules(
        library_root, story_id=str(request["story_id"]), timeline_id=str(request["timeline_id"]), module_type="rule"
    )
    judgment = select_active_modules(
        library_root, story_id=str(request["story_id"]), timeline_id=str(request["timeline_id"]), module_type="judgment_spec"
    )
    style = select_active_modules(
        library_root, story_id=str(request["story_id"]), timeline_id=str(request["timeline_id"]), module_type="style_audit"
    )
    targets = [
        str(planning_artifact_path(library_root, str(request["story_id"]), filename))
        for filename in PLANNING_ARTIFACT_FILES
    ]
    return {
        "planning_inspection": {
            "task_identity": request,
            "outline_stack": preparation.stack_value,
            "resolved_outline_contract": preparation.resolved_outline_contract,
            "retrieval_plan": {
                "current_state": "active exact story/timeline; relevant characters + current world only",
                "relevant_history": "最多三个直接前置 canon scenes",
                "canon_constraints": "与当前 contract/node 文本相关的最多十二份 canon",
                "feedback": "与当前任务相关的最多五份 active feedback",
                "raw_outline_files_after_resolve": False,
            },
            "active_modules": {
                "ruler": ruler.document_ids,
                "judgment": judgment.document_ids,
                "style": style.document_ids,
            },
            "runtime_targets": targets,
            "model_called": False,
            "runtime_written": False,
            "generator_executed": False,
        }
    }


def _load_runtime_artifact(path: Path, expected_key: str) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise PlanningPipelineError("JUDGMENT_OUTPUT_INVALID", "runtime_validation", f"无法读取 runtime: {path}") from exc
    if not isinstance(value, dict) or not isinstance(value.get("metadata"), dict):
        raise PlanningPipelineError("JUDGMENT_OUTPUT_INVALID", "runtime_validation", f"runtime metadata 缺失: {path}")
    if value["metadata"].get("status") != "runtime" or value["metadata"].get("document_type") != "runtime_artifact":
        raise PlanningPipelineError("JUDGMENT_OUTPUT_INVALID", "runtime_validation", f"runtime 状态无效: {path}")
    payload = value.get(expected_key)
    if not isinstance(payload, dict):
        raise PlanningPipelineError("JUDGMENT_OUTPUT_INVALID", "runtime_validation", f"runtime payload 缺失: {expected_key}")
    return value["metadata"], payload


def validate_planning_runtime(
    library_root: Path,
    index_root: Path,
    *,
    story_id: str,
) -> dict[str, Any]:
    root = _ensure_child(planning_current_task_root(library_root, story_id), story_runtime_root(library_root, story_id), "current-task")
    if not root.is_dir():
        raise PlanningPipelineError("JUDGMENT_OUTPUT_INVALID", "runtime_validation", f"runtime current-task 不存在: {root}")
    keys = {
        "planning-request.yaml": "planning_request",
        "outline-stack.yaml": "outline_stack",
        "resolved-outline-contract.yaml": "resolved_outline_contract",
        "retrieved-context.yaml": "retrieved_context",
        "ruler-input.yaml": "ruler_input",
        "execution-contract.yaml": "execution_contract",
        "writing-context.yaml": "writing_context",
        "judgment-input.yaml": "judgment_input",
        "generation-plan.yaml": "generation_plan",
        "planning-validation.yaml": "planning_validation",
    }
    payloads: dict[str, dict[str, Any]] = {}
    task_ids: set[str] = set()
    artifact_metadata: list[dict[str, Any]] = []
    for filename, key in keys.items():
        path = _ensure_child(root / filename, root, "runtime artifact")
        metadata, payload = _load_runtime_artifact(path, key)
        task_ids.add(str(metadata.get("task_id")))
        artifact_metadata.append(metadata)
        payloads[key] = payload
    if len(task_ids) != 1 or task_ids == {"None"}:
        raise PlanningPipelineError("JUDGMENT_OUTPUT_INVALID", "runtime_validation", "runtime artifacts task_id 不一致")
    request = payloads["planning_request"]
    if request.get("story_id") != story_id:
        raise PlanningPipelineError(
            "CROSS_STORY_RETRIEVAL", "runtime_validation", "runtime request 与目标 story_id 不一致"
        )
    identity_keys = ("story_id", "timeline_id", "volume", "chapter", "scene")
    expected_identity = {key: request.get(key) for key in identity_keys}
    for metadata in artifact_metadata:
        if any(metadata.get(key) != value for key, value in expected_identity.items()):
            raise PlanningPipelineError(
                "CROSS_STORY_RETRIEVAL", "runtime_validation", "runtime artifact identity 不一致"
            )
    resolved = payloads["resolved_outline_contract"]
    execution = payloads["execution_contract"]
    generation = payloads["generation_plan"]
    if any(resolved.get("identity", {}).get(key) != request.get(key) for key in (*identity_keys, "arc")):
        raise PlanningPipelineError(
            "CROSS_STORY_RETRIEVAL", "runtime_validation", "resolved contract identity 不一致"
        )
    stack_sources = payloads["outline_stack"].get("sources", [])
    stack_identity = payloads["outline_stack"].get("identity", {})
    if any(stack_identity.get(key) != request.get(key) for key in identity_keys):
        raise PlanningPipelineError("CROSS_STORY_RETRIEVAL", "runtime_validation", "Outline Stack identity 不一致")
    expected_key_prefix = f"{story_id}|{request.get('timeline_id')}|"
    outline_root = story_root(library_root, story_id) / "outline"
    if any(
        not str(row.get("document_key", "")).startswith(expected_key_prefix)
        or not _ensure_child(Path(str(row.get("path", ""))), outline_root, "Outline Stack source").is_file()
        for row in stack_sources if isinstance(row, dict)
    ):
        raise PlanningPipelineError("CROSS_STORY_RETRIEVAL", "runtime_validation", "Outline Stack 混入其他故事")
    source_index = payloads["retrieved_context"].get("source_index", [])
    if any(
        row.get("story_id") != story_id or row.get("timeline_id") != request.get("timeline_id")
        for row in source_index if isinstance(row, dict)
    ):
        raise PlanningPipelineError("CROSS_STORY_RETRIEVAL", "runtime_validation", "retrieved_context 混入其他故事")
    if payloads["ruler_input"].get("outline_contract") != resolved:
        raise PlanningPipelineError("RULER_INPUT_INVALID", "runtime_validation", "Ruler 未唯一绑定 resolved contract")
    if payloads["ruler_input"].get("provenance", {}).get("raw_outline_files_supplied") is not False:
        raise PlanningPipelineError("RULER_INPUT_INVALID", "runtime_validation", "Ruler input 含未解析原始 Outline")
    if payloads["judgment_input"].get("execution_contract") != execution:
        raise PlanningPipelineError("JUDGMENT_INPUT_INVALID", "runtime_validation", "Judgment 未绑定 execution contract")
    execution_report = validate_execution_contract(execution, request, resolved)
    generation_report = validate_generation_plan(generation, execution, resolved)
    validation = payloads["planning_validation"]
    provenance = validation.get("provenance")
    if not isinstance(provenance, dict) or not all(
        isinstance(provenance.get(key), list)
        for key in ("ruler_module_ids", "judgment_module_ids", "style_module_ids")
    ) or not isinstance(provenance.get("executor"), dict):
        raise PlanningPipelineError("JUDGMENT_OUTPUT_INVALID", "runtime_validation", "planning provenance 缺失")
    if validation.get("stage_order") != list(PLANNING_STAGE_ORDER):
        raise PlanningPipelineError("JUDGMENT_OUTPUT_INVALID", "runtime_validation", "stage_order 无效")
    if validation.get("generator_executed") is not False or validation.get("stop_reason") != "STOP_BEFORE_GENERATOR":
        raise PlanningPipelineError("STOP_BEFORE_GENERATOR", "runtime_validation", "Pipeline 未正确停在 Generator 前")
    forbidden = [
        path.name for path in root.iterdir()
        if path.is_file() and any(marker in path.name for marker in ("skeleton", "rendered", "audit", "revision"))
    ]
    if forbidden:
        raise PlanningPipelineError("STOP_BEFORE_GENERATOR", "runtime_validation", f"出现禁止阶段产物: {forbidden}")
    current = snapshot_persistent_state(library_root, index_root, story_id)
    recorded = validation.get("persistent_state_after", {})
    if not isinstance(recorded, dict) or recorded.get("digest") != current.digest:
        raise PlanningPipelineError("FORBIDDEN_PERSISTENT_WRITE", "runtime_validation", "正式资料或索引已偏离 planning manifest")
    return {
        "planning_runtime_validation": {
            "valid": True,
            "task_id": next(iter(task_ids)),
            "execution_contract": execution_report,
            "generation_plan": generation_report,
            "persistent_state_unchanged": True,
            "next_stage": "generator",
            "generator_executed": False,
            "stop_reason": "STOP_BEFORE_GENERATOR",
        }
    }
