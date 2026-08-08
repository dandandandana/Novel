from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal, Mapping, Protocol, Sequence

import yaml

from .documents import RagDocument, load_document, read_yaml_mapping, registry_values
from .generator_coverage import (
    COVERAGE_CONTRACT_VERSION,
    CanonicalizationResult,
    build_coverage_repair_input,
    canonicalize_draft_coverage,
    compute_planned_node_budget,
    compute_rendering_node_budget,
    coverage_contract_payload,
    coverage_repair_invariants,
    coverage_repair_output_schema,
    expected_authorization,
    expected_budget,
    generator_stage_output_schema,
    merge_targets,
    planned_chars,
    stable_json_hash,
    validate_draft_coverage,
)
from .index import SqliteIndex
from .layout import (
    GENERATOR_ARTIFACT_FILES,
    PLANNING_ARTIFACT_FILES,
    planning_current_task_root,
    shared_index_path,
    shared_root,
    story_index_path,
    story_registry_root,
    story_root,
    story_runtime_root,
)
from .outline import ensure_within_workspace
from .planning import (
    PlanningPipelineError,
    StageModuleSelection,
    select_active_modules,
    snapshot_persistent_state,
    validate_execution_contract,
    validate_generation_plan,
)
from .service import load_valid_documents


GENERATOR_BASE_IDS = {
    "generator-global",
    "generator-skeleton",
    "generator-rendering",
    "generator-dialogue",
    "generator-action",
    "generator-emotion",
    "generator-exposition",
}

GENERATOR_RUNTIME_FILES = GENERATOR_ARTIFACT_FILES

SKELETON_STAGE_ORDER = (
    "planning_handoff_validation",
    "generator_spec_selection",
    "generator_input",
    "generator_input_validation",
    "generator_skeleton",
    "coverage_canonicalization",
    "coverage_validation",
    "optional_coverage_only_repair",
    "skeleton_validation",
    "stop_before_rendering",
)

RENDERING_STAGE_ORDER = (
    "planning_handoff_validation",
    "generator_spec_selection",
    "generator_input_validation",
    "skeleton_validation",
    "generator_rendering",
    "coverage_canonicalization",
    "coverage_validation",
    "optional_coverage_only_repair",
    "rendering_validation",
    "stop_before_audit",
)

PRIORITY_RANK = {"registry": 0, "low": 1, "normal": 2, "high": 3, "highest": 4}
SCOPE_RANK = {"global": 0, "story": 1, "timeline": 2, "task": 3, "scene": 4}


class GeneratorPipelineError(RuntimeError):
    def __init__(
        self,
        code: str,
        stage: str,
        message: str,
        *,
        task_id: str | None = None,
        retryable: bool = False,
        source_ids: Sequence[str] | None = None,
        attempt: int | None = None,
        path: str | None = None,
        plan_node_ids: Sequence[str] | None = None,
        details: Mapping[str, Any] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.stage = stage
        self.task_id = task_id
        self.retryable = retryable
        self.source_ids = tuple(str(value) for value in (source_ids or ()))
        self.attempt = attempt
        self.path = path
        self.plan_node_ids = tuple(str(value) for value in (plan_node_ids or ()))
        self.details = dict(details or {})

    def as_dict(self) -> dict[str, Any]:
        return {
            "generator_error": {
                "code": self.code,
                "stage": self.stage,
                "message": str(self),
                "task_id": self.task_id,
                "retryable": self.retryable,
                "source_ids": list(self.source_ids),
                "attempt": self.attempt,
                "path": self.path,
                "plan_node_ids": list(self.plan_node_ids),
                "details": self.details,
            }
        }


class GeneratorExecutorFailure(RuntimeError):
    def __init__(self, kind: str, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.kind = kind
        self.retryable = retryable


class GeneratorStageExecutor(Protocol):
    def run(
        self,
        stage: Literal[
            "generator_skeleton",
            "generator_rendering",
            "generator_skeleton_coverage_repair",
            "generator_rendering_coverage_repair",
        ],
        system_spec: str,
        payload: Mapping[str, object],
        output_schema: Mapping[str, object],
    ) -> Mapping[str, object] | str:
        ...


@dataclass(frozen=True)
class GeneratorModuleSelection:
    identity: dict[str, Any]
    documents: tuple[RagDocument, ...]
    selected: tuple[dict[str, Any], ...]
    excluded: tuple[dict[str, Any], ...]
    conflicts: tuple[dict[str, Any], ...]
    system_spec: str

    @property
    def document_ids(self) -> list[str]:
        return [document.document_id for document in self.documents]

    def as_dict(self) -> dict[str, Any]:
        return {
            "generator_module_selection": {
                "identity": copy.deepcopy(self.identity),
                "selected": copy.deepcopy(list(self.selected)),
                "excluded": copy.deepcopy(list(self.excluded)),
                "conflicts": copy.deepcopy(list(self.conflicts)),
            }
        }


@dataclass(frozen=True)
class GeneratorPlanningHandoff:
    root: Path
    request: dict[str, Any]
    resolved_outline_contract: dict[str, Any]
    execution_contract: dict[str, Any]
    writing_context: dict[str, Any]
    generation_plan: dict[str, Any]
    planning_validation: dict[str, Any]

    @property
    def task_id(self) -> str:
        return str(self.request["request_id"])


def _stable_hash(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _ensure_child(path: Path, parent: Path, label: str, *, must_exist: bool = False) -> Path:
    target = ensure_within_workspace(path)
    root = ensure_within_workspace(parent)
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise GeneratorPipelineError("WORKSPACE_VIOLATION", "workspace", f"{label} 越界: {target}") from exc
    if must_exist and not target.exists():
        raise GeneratorPipelineError("GENERATOR_INPUT_INVALID", "workspace", f"{label} 不存在: {target}")
    return target


def _active_versions(row: Mapping[str, Any]) -> list[str]:
    values = row.get("active_versions")
    if isinstance(values, list):
        return [str(value) for value in values if value]
    value = row.get("active_version")
    return [str(value)] if value else []


def _selector_values(value: Any) -> set[str]:
    if isinstance(value, list):
        return {str(item) for item in value if item not in (None, "")}
    if value in (None, ""):
        return {"all"}
    return {str(value)}


def _matches_generator(document: RagDocument, task_type: str, scene_types: Sequence[str]) -> tuple[bool, str]:
    metadata = document.metadata
    task_values = _selector_values(metadata.get("task_type"))
    if "all" not in task_values and task_type not in task_values:
        return False, "task_type 不匹配"
    scene_values = _selector_values(metadata.get("scene_type"))
    requested_scenes = {str(value) for value in scene_types if value}
    if "all" not in scene_values and not (requested_scenes & scene_values):
        return False, "scene_type 不匹配"
    generator = document.body.get("generator", {}) if isinstance(document.body, dict) else {}
    applicable = generator.get("applicable_when", {}) if isinstance(generator, dict) else {}
    if isinstance(applicable, dict):
        body_tasks = _selector_values(applicable.get("task_types"))
        body_scenes = _selector_values(applicable.get("scene_types"))
        if "all" not in body_tasks and task_type not in body_tasks:
            return False, "applicable_when.task_types 不匹配"
        if "all" not in body_scenes and not (requested_scenes & body_scenes):
            return False, "applicable_when.scene_types 不匹配"
    return True, "selector 精确匹配"


def validate_generator_specs(library_root: Path, *, story_id: str | None = None) -> dict[str, Any]:
    documents, issues = load_valid_documents(library_root, story_id=story_id, include_shared=True)
    generator_documents = [doc for doc in documents if doc.metadata.get("document_type") == "generator_spec"]
    generator_paths = {
        issue.path for issue in issues
        if "generator" in issue.path.parts or "Generator" in issue.message or "generator" in issue.message
    }
    relevant_issues = [
        f"{issue.path}: {issue.message}" for issue in issues
        if issue.path in generator_paths
        or issue.path.name in {"module-defaults.yaml", "module-map.yaml", "version-map.yaml"}
        and "generator" in issue.message.lower()
    ]
    active = [doc for doc in generator_documents if doc.metadata.get("status") == "active"]
    return {
        "generator_spec_validation": {
            "valid": not relevant_issues,
            "documents": len(generator_documents),
            "active": len(active),
            "document_ids": [doc.document_id for doc in generator_documents],
            "errors": relevant_issues,
        }
    }


def _indexed_generator_ids(index_root: Path, story_id: str, timeline_id: str) -> set[str]:
    result: set[str] = set()
    shared_path = shared_index_path(index_root)
    if shared_path.is_file():
        result.update(
            row.document_id for row in SqliteIndex(shared_path).filter_documents(
                "__shared__", "global", document_type="generator_spec", statuses=["active"]
            )
        )
    story_path = story_index_path(index_root, story_id)
    if story_path.is_file():
        result.update(
            row.document_id for row in SqliteIndex(story_path).filter_documents(
                story_id, timeline_id, document_type="generator_spec", statuses=["active"]
            )
        )
    return result


def _selection_record(document: RagDocument, reason: str) -> dict[str, Any]:
    metadata = document.metadata
    return {
        "document_id": document.document_id,
        "generator_id": metadata.get("generator_id"),
        "version": metadata.get("version"),
        "scope": metadata.get("generator_scope"),
        "task_type": metadata.get("task_type"),
        "scene_type": metadata.get("scene_type"),
        "priority": metadata.get("priority"),
        "enforcement": metadata.get("enforcement"),
        "source_path": str(document.path.resolve()),
        "reason": reason,
    }


def select_generator_specs(
    library_root: Path,
    index_root: Path,
    *,
    story_id: str,
    timeline_id: str,
    task_type: str,
    scene_types: Sequence[str] = (),
) -> GeneratorModuleSelection:
    stories, timelines = registry_values(library_root)
    if story_id not in stories or (story_id, timeline_id) not in timelines:
        raise GeneratorPipelineError(
            "GENERATOR_IDENTITY_MISMATCH", "generator_spec_selection",
            f"未注册作品/世界线: {story_id}/{timeline_id}",
        )
    module_map_path = story_registry_root(library_root, story_id) / "module-map.yaml"
    rows = read_yaml_mapping(module_map_path).get("modules", [])
    matching = [
        row for row in rows if isinstance(row, dict)
        and row.get("story_id") == story_id
        and row.get("timeline_id") == timeline_id
        and row.get("module_type") == "generator_spec"
    ] if isinstance(rows, list) else []
    if not matching:
        defaults = read_yaml_mapping(shared_root(library_root) / "registry/module-defaults.yaml").get("modules", [])
        matching = [
            row for row in defaults if isinstance(row, dict) and row.get("module_type") == "generator_spec"
        ] if isinstance(defaults, list) else []
    active_ids: list[str] = []
    for row in matching:
        for document_id in _active_versions(row):
            if document_id not in active_ids:
                active_ids.append(document_id)
    if not active_ids:
        raise GeneratorPipelineError("GENERATOR_SPEC_NOT_FOUND", "generator_spec_selection", "没有 active Generator Specs")

    documents, issues = load_valid_documents(library_root, story_id=story_id, include_shared=True)
    if issues:
        raise GeneratorPipelineError(
            "GENERATOR_SPEC_NOT_FOUND", "generator_spec_selection", "Generator 选择前仓库校验失败",
            details={"issues": [f"{issue.path}: {issue.message}" for issue in issues[:30]]},
        )
    generator_documents = [doc for doc in documents if doc.metadata.get("document_type") == "generator_spec"]
    by_id = {document.document_id: document for document in generator_documents}
    indexed_ids = _indexed_generator_ids(index_root, story_id, timeline_id)
    candidates: list[RagDocument] = []
    excluded: list[dict[str, Any]] = []
    for document in generator_documents:
        if document.document_id not in active_ids:
            excluded.append(_selection_record(document, "未被当前 module-map 选择" if document.metadata.get("status") == "active" else f"status={document.metadata.get('status')}"))
    for document_id in active_ids:
        document = by_id.get(document_id)
        if document is None:
            raise GeneratorPipelineError(
                "GENERATOR_SPEC_NOT_FOUND", "generator_spec_selection", f"module-map 指向不存在 Generator Spec: {document_id}",
                source_ids=[document_id],
            )
        metadata = document.metadata
        if metadata.get("status") != "active" or metadata.get("module_type") != "generator":
            raise GeneratorPipelineError(
                "GENERATOR_SPEC_NOT_FOUND", "generator_spec_selection", f"Generator Spec 非 active 或类型错误: {document_id}",
                source_ids=[document_id],
            )
        identity = (str(metadata.get("story_id")), str(metadata.get("timeline_id")))
        if identity not in (("__shared__", "global"), (story_id, timeline_id)):
            raise GeneratorPipelineError(
                "GENERATOR_IDENTITY_MISMATCH", "generator_spec_selection", f"Generator Spec 越过 story/timeline: {document_id}",
                source_ids=[document_id],
            )
        if document_id not in indexed_ids:
            raise GeneratorPipelineError(
                "GENERATOR_SPEC_NOT_FOUND", "generator_spec_selection", f"Generator Spec 尚未进入隔离索引: {document_id}",
                source_ids=[document_id],
            )
        matches, reason = _matches_generator(document, task_type, scene_types)
        if matches:
            candidates.append(document)
        else:
            excluded.append(_selection_record(document, reason))

    selected: list[RagDocument] = []
    conflicts: list[dict[str, Any]] = []
    by_generator: dict[str, list[RagDocument]] = {}
    for document in candidates:
        by_generator.setdefault(str(document.metadata.get("generator_id")), []).append(document)
    for generator_id, group in by_generator.items():
        highest_scope = max(SCOPE_RANK.get(str(doc.metadata.get("generator_scope")), -1) for doc in group)
        scoped = [doc for doc in group if SCOPE_RANK.get(str(doc.metadata.get("generator_scope")), -1) == highest_scope]
        highest_priority = max(PRIORITY_RANK.get(str(doc.metadata.get("priority")), 2) for doc in scoped)
        finalists = [doc for doc in scoped if PRIORITY_RANK.get(str(doc.metadata.get("priority")), 2) == highest_priority]
        mandatory = [doc for doc in finalists if doc.metadata.get("enforcement") == "mandatory"]
        if len(mandatory) > 1:
            conflicts.append({
                "generator_id": generator_id,
                "document_ids": [doc.document_id for doc in mandatory],
                "reason": "同一 selector key 存在无法排序的 mandatory active Specs",
            })
            continue
        chosen = mandatory[0] if mandatory else finalists[0]
        selected.append(chosen)
        for document in group:
            if document is not chosen:
                excluded.append(_selection_record(document, f"被更具体或更高优先级 {chosen.document_id} 覆盖"))
    if conflicts:
        raise GeneratorPipelineError(
            "GENERATOR_SPEC_CONFLICT", "generator_spec_selection", "Generator Spec mandatory 冲突",
            source_ids=[item for row in conflicts for item in row["document_ids"]],
            details={"conflicts": conflicts},
        )
    selected.sort(key=lambda doc: (SCOPE_RANK.get(str(doc.metadata.get("generator_scope")), 0), doc.document_id))
    selected_ids = {str(doc.metadata.get("generator_id")) for doc in selected}
    missing_base = sorted(GENERATOR_BASE_IDS - selected_ids)
    if missing_base:
        raise GeneratorPipelineError(
            "GENERATOR_SPEC_NOT_FOUND", "generator_spec_selection", f"缺少基础 Generator Specs: {missing_base}",
            source_ids=missing_base,
        )
    identity = {
        "story_id": story_id,
        "timeline_id": timeline_id,
        "task_type": task_type,
        "scene_types": list(scene_types),
    }
    selected_records = tuple(_selection_record(doc, "module-map active + selector 精确匹配") for doc in selected)
    system_spec = yaml.safe_dump(
        {"active_generator_specs": [{"metadata": copy.deepcopy(doc.metadata), **copy.deepcopy(doc.body)} for doc in selected]},
        allow_unicode=True, sort_keys=False, width=120,
    )
    return GeneratorModuleSelection(identity, tuple(selected), selected_records, tuple(excluded), tuple(conflicts), system_spec)


def _load_runtime_payload(path: Path, key: str) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise GeneratorPipelineError("GENERATOR_INPUT_INVALID", "planning_handoff", f"无法读取 runtime: {path}") from exc
    if not isinstance(value, dict) or not isinstance(value.get("metadata"), dict):
        raise GeneratorPipelineError("GENERATOR_INPUT_INVALID", "planning_handoff", f"runtime metadata 缺失: {path}")
    metadata = value["metadata"]
    if metadata.get("status") != "runtime" or metadata.get("document_type") != "runtime_artifact":
        raise GeneratorPipelineError("GENERATOR_INPUT_INVALID", "planning_handoff", f"runtime 状态无效: {path}")
    payload = value.get(key)
    if not isinstance(payload, dict):
        raise GeneratorPipelineError("GENERATOR_INPUT_INVALID", "planning_handoff", f"runtime payload 缺失: {key}")
    return metadata, copy.deepcopy(payload)


def load_generator_planning_handoff(
    library_root: Path,
    index_root: Path,
    *,
    story_id: str,
) -> GeneratorPlanningHandoff:
    root = _ensure_child(
        planning_current_task_root(library_root, story_id), story_runtime_root(library_root, story_id),
        "Generator current-task", must_exist=True,
    )
    mapping = {
        "planning-request.yaml": "planning_request",
        "resolved-outline-contract.yaml": "resolved_outline_contract",
        "execution-contract.yaml": "execution_contract",
        "writing-context.yaml": "writing_context",
        "generation-plan.yaml": "generation_plan",
        "planning-validation.yaml": "planning_validation",
    }
    payloads: dict[str, dict[str, Any]] = {}
    metadata_rows: list[dict[str, Any]] = []
    for filename, key in mapping.items():
        metadata, payload = _load_runtime_payload(_ensure_child(root / filename, root, filename, must_exist=True), key)
        metadata_rows.append(metadata)
        payloads[key] = payload
    request = payloads["planning_request"]
    task_id = str(request.get("request_id", ""))
    if not task_id or request.get("story_id") != story_id:
        raise GeneratorPipelineError("GENERATOR_IDENTITY_MISMATCH", "planning_handoff", "Planning task/story identity 无效", task_id=task_id or None)
    identity_keys = ("story_id", "timeline_id", "volume", "chapter", "scene")
    if any(
        metadata.get("task_id") != task_id
        or any(metadata.get(key) != request.get(key) for key in identity_keys)
        for metadata in metadata_rows
    ):
        raise GeneratorPipelineError("GENERATOR_IDENTITY_MISMATCH", "planning_handoff", "Planning runtime artifacts identity 不一致", task_id=task_id)
    validation = payloads["planning_validation"]
    if validation.get("status") != "passed" or validation.get("stop_reason") != "STOP_BEFORE_GENERATOR":
        raise GeneratorPipelineError("GENERATOR_INPUT_INVALID", "planning_handoff", "Planning task 未成功停在 Generator 前", task_id=task_id)
    if validation.get("generator_executed") is not False:
        raise GeneratorPipelineError("GENERATOR_INPUT_INVALID", "planning_handoff", "Planning validation generator_executed 非 false", task_id=task_id)
    resolved = payloads["resolved_outline_contract"]
    execution = payloads["execution_contract"]
    generation = payloads["generation_plan"]
    try:
        execution_report = validate_execution_contract(execution, request, resolved)
        generation_report = validate_generation_plan(generation, execution, resolved)
    except PlanningPipelineError as exc:
        raise GeneratorPipelineError(
            "GENERATOR_INPUT_INVALID", "planning_handoff", f"Planning contract/plan validation failed: {exc.code}",
            task_id=task_id, source_ids=exc.source_ids, details=exc.details,
        ) from exc
    if validation.get("execution_contract", {}).get("valid") is not True or validation.get("generation_plan", {}).get("valid") is not True:
        raise GeneratorPipelineError("GENERATOR_INPUT_INVALID", "planning_handoff", "Planning validation evidence 无效", task_id=task_id)
    writing = payloads["writing_context"]
    expected_identity = {key: request.get(key) for key in (*identity_keys, "arc")}
    if not isinstance(writing.get("identity"), dict) or any(writing["identity"].get(key) != value for key, value in expected_identity.items()):
        raise GeneratorPipelineError("GENERATOR_IDENTITY_MISMATCH", "planning_handoff", "writing_context identity 不一致", task_id=task_id)
    if execution.get("blocking_unknowns"):
        raise GeneratorPipelineError("GENERATOR_INPUT_INVALID", "planning_handoff", "blocking_unknowns 未清除", task_id=task_id)
    recorded = validation.get("persistent_state_after", {})
    current = snapshot_persistent_state(library_root, index_root, story_id)
    if not isinstance(recorded, dict) or recorded.get("digest") != current.digest:
        raise GeneratorPipelineError("GENERATOR_PERSISTENT_WRITE", "planning_handoff", "正式资料或索引偏离 Planning manifest", task_id=task_id)
    validation["generator_handoff_revalidation"] = {
        "execution_contract": execution_report,
        "generation_plan": generation_report,
    }
    return GeneratorPlanningHandoff(root, request, resolved, execution, writing, generation, validation)


def _generator_spec_payload(document: RagDocument) -> dict[str, Any]:
    return {
        "metadata": {
            key: copy.deepcopy(document.metadata.get(key))
            for key in (
                "document_id", "generator_id", "story_id", "timeline_id", "generator_scope",
                "task_type", "scene_type", "priority", "enforcement", "version", "status",
            )
        },
        "generator": copy.deepcopy(document.body.get("generator", {})),
    }


def build_generator_input(
    handoff: GeneratorPlanningHandoff,
    generator_modules: GeneratorModuleSelection,
    style_modules: StageModuleSelection,
    *,
    approved_samples: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    request = handoff.request
    execution_id = f"execution-contract-{_stable_hash(handoff.execution_contract)[:16]}"
    generation_id = f"generation-plan-{_stable_hash(handoff.generation_plan)[:16]}"
    module_versions = [
        {
            "document_id": document.document_id,
            "generator_id": document.metadata.get("generator_id"),
            "version": document.metadata.get("version"),
        }
        for document in generator_modules.documents
    ]
    source_ids = [
        str(row.get("source_id")) for row in handoff.writing_context.get("source_index", [])
        if isinstance(row, dict) and row.get("source_id")
    ]
    value = {
        "generator_input": {
            "metadata": {
                "task_id": handoff.task_id,
                "status": "runtime",
                "story_id": request.get("story_id"),
                "timeline_id": request.get("timeline_id"),
                "volume": request.get("volume"),
                "chapter": request.get("chapter"),
                "scene": request.get("scene"),
                "task_type": request.get("task_type"),
                "scene_types": copy.deepcopy(request.get("scene_types", [])),
            },
            "execution_contract": copy.deepcopy(handoff.execution_contract),
            "generation_plan": copy.deepcopy(handoff.generation_plan),
            "writing_context": copy.deepcopy(handoff.writing_context),
            "active_generator_specs": [_generator_spec_payload(document) for document in generator_modules.documents],
            "active_style_rules": style_modules.summaries(),
            "approved_samples": [copy.deepcopy(dict(sample)) for sample in approved_samples],
            "provenance": {
                "planning_task_id": handoff.task_id,
                "execution_contract_id": execution_id,
                "generation_plan_id": generation_id,
                "module_versions": module_versions,
                "style_module_ids": style_modules.document_ids,
                "source_ids": list(dict.fromkeys(source_ids)),
                "raw_outline_supplied": False,
                "full_history_supplied": False,
            },
            "validation_evidence": {
                "planning_status": handoff.planning_validation.get("status"),
                "planning_stop_reason": handoff.planning_validation.get("stop_reason"),
                "execution_contract_valid": True,
                "generation_plan_valid": True,
                "execution_contract_sha256": _stable_hash(handoff.execution_contract),
                "generation_plan_sha256": _stable_hash(handoff.generation_plan),
                "writing_context_sha256": _stable_hash(handoff.writing_context),
            },
        }
    }
    value["generator_input"]["draft_coverage_contract"] = coverage_contract_payload(value["generator_input"])
    validate_generator_input(value["generator_input"], handoff=handoff)
    return value


def _walk_keys(value: Any) -> set[str]:
    result: set[str] = set()
    if isinstance(value, dict):
        for key, child in value.items():
            result.add(str(key))
            result.update(_walk_keys(child))
    elif isinstance(value, list):
        for child in value:
            result.update(_walk_keys(child))
    return result


def validate_generator_input(
    generator_input: Mapping[str, Any],
    *,
    handoff: GeneratorPlanningHandoff | None = None,
) -> dict[str, Any]:
    errors: list[str] = []
    metadata = generator_input.get("metadata")
    task_id = str(metadata.get("task_id", "")) if isinstance(metadata, dict) else ""
    if not isinstance(metadata, dict):
        errors.append("metadata 必须是映射")
        metadata = {}
    for key in ("task_id", "story_id", "timeline_id", "volume", "chapter", "task_type"):
        if metadata.get(key) in (None, ""):
            errors.append(f"metadata.{key} 不能为空")
    if metadata.get("status") != "runtime":
        errors.append("metadata.status 必须为 runtime")
    for key in (
        "execution_contract",
        "generation_plan",
        "writing_context",
        "provenance",
        "validation_evidence",
        "draft_coverage_contract",
    ):
        if not isinstance(generator_input.get(key), dict):
            errors.append(f"{key} 必须是映射")
    for key in ("active_generator_specs", "active_style_rules", "approved_samples"):
        if not isinstance(generator_input.get(key), list):
            errors.append(f"{key} 必须是列表")
    execution_raw = generator_input.get("execution_contract")
    generation_raw = generator_input.get("generation_plan")
    writing_raw = generator_input.get("writing_context")
    execution = execution_raw if isinstance(execution_raw, dict) else {}
    generation = generation_raw if isinstance(generation_raw, dict) else {}
    writing = writing_raw if isinstance(writing_raw, dict) else {}
    identity_keys = ("story_id", "timeline_id", "volume", "chapter", "scene")
    if isinstance(execution_raw, dict):
        execution_identity = execution.get("identity", {})
        if not isinstance(execution_identity, dict) or any(execution_identity.get(key) != metadata.get(key) for key in identity_keys):
            errors.append("execution_contract identity 与 metadata 不一致")
        if execution.get("blocking_unknowns"):
            errors.append("execution_contract 仍含 blocking_unknowns")
    if isinstance(writing_raw, dict) and (not isinstance(writing.get("identity"), dict) or any(
        writing.get("identity", {}).get(key) != metadata.get(key) for key in identity_keys
    )):
        errors.append("writing_context identity 与 metadata 不一致")
    forbidden_bypass = _walk_keys(generator_input) & {
        "resolved_outline_contract", "outline_contract", "outline_stack", "retrieved_context", "relevant_history"
    }
    if forbidden_bypass:
        errors.append(f"generator_input 含旁路/过量输入: {sorted(forbidden_bypass)}")
    specs = generator_input.get("active_generator_specs", [])
    generator_ids: set[str] = set()
    for spec in specs if isinstance(specs, list) else []:
        spec_metadata = spec.get("metadata", {}) if isinstance(spec, dict) else {}
        if not isinstance(spec_metadata, dict) or spec_metadata.get("status") != "active":
            errors.append("active_generator_specs 含非 active Spec")
            continue
        if spec_metadata.get("story_id") not in {"__shared__", metadata.get("story_id")}:
            errors.append("active_generator_specs 混入其他 story")
        if spec_metadata.get("timeline_id") not in {"global", metadata.get("timeline_id")}:
            errors.append("active_generator_specs 混入其他 timeline")
        generator_ids.add(str(spec_metadata.get("generator_id")))
    if not GENERATOR_BASE_IDS <= generator_ids:
        errors.append(f"缺少基础 Generator Specs: {sorted(GENERATOR_BASE_IDS - generator_ids)}")
    if not generator_input.get("active_style_rules"):
        errors.append("mandatory Style Audit 缺失")
    evidence = generator_input.get("validation_evidence", {})
    if not isinstance(evidence, dict) or evidence.get("planning_status") != "passed" or evidence.get("planning_stop_reason") != "STOP_BEFORE_GENERATOR":
        errors.append("Planning validation evidence 无效")
    if isinstance(evidence, dict):
        if evidence.get("execution_contract_sha256") != _stable_hash(execution):
            errors.append("execution_contract hash 不匹配")
        if evidence.get("generation_plan_sha256") != _stable_hash(generation):
            errors.append("generation_plan hash 不匹配")
        if evidence.get("writing_context_sha256") != _stable_hash(writing):
            errors.append("writing_context hash 不匹配")
    provenance = generator_input.get("provenance", {})
    if not isinstance(provenance, dict):
        errors.append("provenance 必须是映射")
    else:
        if provenance.get("planning_task_id") != metadata.get("task_id"):
            errors.append("provenance.planning_task_id 不匹配")
        for key in ("execution_contract_id", "generation_plan_id"):
            if not provenance.get(key):
                errors.append(f"provenance.{key} 缺失")
        if not isinstance(provenance.get("module_versions"), list) or not provenance.get("module_versions"):
            errors.append("provenance.module_versions 缺失")
        if provenance.get("raw_outline_supplied") is not False or provenance.get("full_history_supplied") is not False:
            errors.append("provenance 声明存在原始 Outline 或整部 History")
    coverage_contract = generator_input.get("draft_coverage_contract")
    if isinstance(coverage_contract, dict):
        expected_contract = coverage_contract_payload(generator_input)
        if coverage_contract != expected_contract:
            errors.append("draft_coverage_contract 与正式 schema/validator 不一致")
    if handoff is not None:
        if metadata.get("task_id") != handoff.task_id:
            errors.append("generator task_id 与 Planning handoff 不一致")
        if execution != handoff.execution_contract or generation != handoff.generation_plan or writing != handoff.writing_context:
            errors.append("generator_input 修改了 Planning handoff")
        try:
            validate_execution_contract(handoff.execution_contract, handoff.request, handoff.resolved_outline_contract)
            validate_generation_plan(handoff.generation_plan, handoff.execution_contract, handoff.resolved_outline_contract)
        except PlanningPipelineError as exc:
            errors.append(f"Planning validator failed: {exc.code}")
    if errors:
        code = "GENERATOR_IDENTITY_MISMATCH" if any("identity" in error or "task_id" in error for error in errors) else "GENERATOR_INPUT_INVALID"
        raise GeneratorPipelineError(
            code, "generator_input_validation", "generator_input 校验失败", task_id=task_id or None,
            details={"errors": errors},
        )
    return {
        "valid": True,
        "task_id": task_id,
        "generator_spec_count": len(specs),
        "style_rule_count": len(generator_input.get("active_style_rules", [])),
        "approved_sample_count": len(generator_input.get("approved_samples", [])),
        "execution_contract_id": provenance.get("execution_contract_id"),
        "generation_plan_id": provenance.get("generation_plan_id"),
    }


# Generator thresholds are deliberately centralized.  They are structural
# guardrails, not a mechanical prose-length formula.
GENERATOR_THRESHOLDS: dict[str, float] = {
    "total_overflow_tolerance": 0.35,
    "average_size_spread": 0.15,
    "s_min_visible_chars": 12.0,
}

WORKFLOW_MARKERS = (
    "generator_input",
    "generation_plan",
    "execution_contract",
    "draft_coverage",
    "skeleton validator",
    "rendering validator",
    "STOP_BEFORE_",
    "RAG 检索",
    "工作流要求",
)


def _flatten_plan_nodes(generation_plan: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    scenes = generation_plan.get("scenes", [])
    if not isinstance(scenes, list):
        return rows
    for scene in scenes:
        if not isinstance(scene, dict) or not isinstance(scene.get("nodes"), list):
            continue
        rows.extend(copy.deepcopy(node) for node in scene["nodes"] if isinstance(node, dict))
    return rows


def _plan_node_map(generator_input: Mapping[str, Any]) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    nodes = _flatten_plan_nodes(generator_input.get("generation_plan", {}))
    return nodes, {str(node.get("node_id")): node for node in nodes if node.get("node_id")}


def _text_values(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(item) for item in value if item not in (None, "")]
    if isinstance(value, dict):
        return [str(item) for item in value.values() if item not in (None, "")]
    return []


def _a_rendering_authorized(node: Mapping[str, Any]) -> bool:
    explicit = node.get("rendering_authorization")
    if explicit in {True, "controlled", "enhance", "authorized", "explicit"}:
        return True
    fields = (
        node.get("allowed_detail"),
        node.get("information_release"),
        node.get("primary_function"),
    )
    combined = " ".join(text for field in fields for text in _text_values(field)).lower()
    return any(marker in combined for marker in ("controlled_rendering", "controlled_information_release", "授权强化", "受控强化"))


def _node_authorization(node: Mapping[str, Any]) -> str:
    return expected_authorization(node)


def _node_planned_chars(generator_input: Mapping[str, Any]) -> dict[str, int]:
    return planned_chars(generator_input)


def _expected_draft_metadata(
    generator_input: Mapping[str, Any],
    *,
    stage: Literal["skeleton", "rendered"],
    based_on_skeleton: str | None,
) -> dict[str, Any]:
    metadata = generator_input["metadata"]
    provenance = generator_input["provenance"]
    return {
        "task_id": metadata.get("task_id"),
        "stage": stage,
        "status": "runtime",
        "story_id": metadata.get("story_id"),
        "timeline_id": metadata.get("timeline_id"),
        "volume": metadata.get("volume"),
        "chapter": metadata.get("chapter"),
        "scene": metadata.get("scene"),
        "execution_contract_id": provenance.get("execution_contract_id"),
        "generation_plan_id": provenance.get("generation_plan_id"),
        "based_on_skeleton": based_on_skeleton,
        "generator_modules": [
            row.get("document_id") for row in provenance.get("module_versions", []) if isinstance(row, dict)
        ],
        "style_modules": copy.deepcopy(provenance.get("style_module_ids", [])),
    }


def _validate_draft_metadata(
    actual: Any,
    expected: Mapping[str, Any],
) -> list[str]:
    if not isinstance(actual, dict):
        return ["draft_metadata must be a mapping"]
    errors = [
        f"draft_metadata.{key} mismatch"
        for key, value in expected.items()
        if actual.get(key) != value
    ]
    if not actual.get("generated_at"):
        errors.append("draft_metadata.generated_at is required")
    return errors


def _stage_output_schema(root: str, stage: str) -> dict[str, Any]:
    if stage not in {"skeleton", "rendering"}:
        raise ValueError(f"Unsupported Generator stage schema: {stage}")
    return generator_stage_output_schema(root, stage)  # type: ignore[arg-type]


def _parse_stage_output(value: Mapping[str, object] | str, root: str, stage: str) -> dict[str, Any]:
    try:
        parsed = yaml.safe_load(value) if isinstance(value, str) else copy.deepcopy(dict(value))
    except (yaml.YAMLError, TypeError, ValueError) as exc:
        raise GeneratorPipelineError(
            f"GENERATOR_{stage.upper()}_INVALID",
            f"generator_{stage}",
            f"{stage} executor returned malformed YAML",
        ) from exc
    if not isinstance(parsed, dict) or set(parsed) != {root} or not isinstance(parsed.get(root), dict):
        raise GeneratorPipelineError(
            f"GENERATOR_{stage.upper()}_INVALID",
            f"generator_{stage}",
            f"{stage} output must contain only the {root} root",
        )
    output = copy.deepcopy(parsed[root])
    required = {"draft_metadata", "content", "draft_coverage", "declarations", "factual_events"}
    if not required <= set(output):
        raise GeneratorPipelineError(
            f"GENERATOR_{stage.upper()}_INVALID",
            f"generator_{stage}",
            f"{stage} output is missing required sections",
            details={"missing": sorted(required - set(output))},
        )
    if isinstance(output.get("content"), str):
        output["content"] = output["content"].rstrip()
    return output


def _run_generator_stage(
    executor: GeneratorStageExecutor | None,
    *,
    stage: Literal["skeleton", "rendering"],
    system_spec: str,
    payload: Mapping[str, object],
    raw_capture: Callable[[Any, str | None], None] | None = None,
) -> dict[str, Any]:
    task_id = str(payload.get("generator_input", {}).get("metadata", {}).get("task_id", "")) if isinstance(payload.get("generator_input"), dict) else None
    error_code = f"GENERATOR_{stage.upper()}_EXECUTION_FAILED"
    if executor is None:
        raise GeneratorPipelineError(
            error_code,
            f"generator_{stage}",
            f"No real executor is configured for generator_{stage}",
            task_id=task_id or None,
        )
    protocol_stage: Literal["generator_skeleton", "generator_rendering"] = f"generator_{stage}"  # type: ignore[assignment]
    root = f"{stage}_output"
    try:
        raw = executor.run(protocol_stage, system_spec, payload, _stage_output_schema(root, stage))
        if raw_capture is not None:
            raw_capture(raw, str(getattr(executor, "last_response_text", "")) or None)
    except GeneratorExecutorFailure as exc:
        code = "WORKSPACE_VIOLATION" if exc.kind == "workspace_violation" else error_code
        raise GeneratorPipelineError(
            code,
            f"generator_{stage}",
            str(exc),
            task_id=task_id or None,
            retryable=exc.retryable,
            details={"executor_kind": exc.kind},
        ) from exc
    except TimeoutError as exc:
        raise GeneratorPipelineError(
            error_code,
            f"generator_{stage}",
            f"generator_{stage} timed out",
            task_id=task_id or None,
            retryable=True,
        ) from exc
    except Exception as exc:
        raise GeneratorPipelineError(
            error_code,
            f"generator_{stage}",
            f"generator_{stage} failed: {type(exc).__name__}",
            task_id=task_id or None,
        ) from exc
    return _parse_stage_output(raw, root, stage)


def run_skeleton_stage(
    executor: GeneratorStageExecutor | None,
    generator_modules: GeneratorModuleSelection,
    generator_input_wrapper: Mapping[str, Any],
    *,
    raw_capture: Callable[[Any, str | None], None] | None = None,
) -> dict[str, Any]:
    generator_input = generator_input_wrapper.get("generator_input")
    if not isinstance(generator_input, dict):
        raise GeneratorPipelineError("GENERATOR_INPUT_INVALID", "generator_skeleton", "generator_input root is missing")
    validate_generator_input(generator_input)
    return _run_generator_stage(
        executor,
        stage="skeleton",
        system_spec=generator_modules.system_spec,
        payload={"generator_input": generator_input},
        raw_capture=raw_capture,
    )


def run_rendering_stage(
    executor: GeneratorStageExecutor | None,
    generator_modules: GeneratorModuleSelection,
    generator_input_wrapper: Mapping[str, Any],
    skeleton_output: Mapping[str, Any],
    skeleton_validation: Mapping[str, Any],
    *,
    raw_capture: Callable[[Any, str | None], None] | None = None,
) -> dict[str, Any]:
    generator_input = generator_input_wrapper.get("generator_input")
    if not isinstance(generator_input, dict):
        raise GeneratorPipelineError("GENERATOR_INPUT_INVALID", "generator_rendering", "generator_input root is missing")
    validate_generator_input(generator_input)
    if skeleton_validation.get("valid") is not True:
        raise GeneratorPipelineError(
            "GENERATOR_SKELETON_INVALID",
            "generator_rendering",
            "Rendering requires a passed skeleton validation",
            task_id=str(generator_input.get("metadata", {}).get("task_id", "")) or None,
        )
    rendering_gate = skeleton_validation.get("rendering_gate")
    required_gate = {
        "skeleton_draft_valid": True,
        "skeleton_coverage_valid": True,
        "draft_hash_match": True,
        "generation_plan_valid": True,
        "unresolved_coverage_errors": 0,
    }
    if not isinstance(rendering_gate, Mapping) or any(
        rendering_gate.get(key) != value for key, value in required_gate.items()
    ):
        raise GeneratorPipelineError(
            "STOP_BEFORE_RENDERING",
            "generator_rendering",
            "Rendering gate is not fully satisfied",
            task_id=str(generator_input.get("metadata", {}).get("task_id", "")) or None,
            details={"rendering_gate": copy.deepcopy(rendering_gate)},
        )
    return _run_generator_stage(
        executor,
        stage="rendering",
        system_spec=generator_modules.system_spec,
        payload={
            "generator_input": generator_input,
            "validated_skeleton": copy.deepcopy(dict(skeleton_output)),
            "skeleton_validation": copy.deepcopy(dict(skeleton_validation)),
        },
        raw_capture=raw_capture,
    )


def build_draft_coverage(
    generator_input: Mapping[str, Any],
    stage_output: Mapping[str, Any],
    *,
    stage: Literal["skeleton", "rendering"],
    skeleton_coverage: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    return _canonicalize_stage_coverage(
        generator_input,
        stage_output,
        stage=stage,
        skeleton_coverage=skeleton_coverage,
    )[1].coverage


def _canonicalize_stage_coverage(
    generator_input: Mapping[str, Any],
    stage_output: Mapping[str, Any],
    *,
    stage: Literal["skeleton", "rendering"],
    skeleton_coverage: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], CanonicalizationResult]:
    metadata = generator_input.get("metadata", {})
    result = canonicalize_draft_coverage(
        stage_output.get("draft_coverage"),
        generation_plan=generator_input.get("generation_plan", {}),
        draft_text=str(stage_output.get("content", "")),
        stage=stage,
        task_identity={
            "task_id": metadata.get("task_id"),
            "story_id": metadata.get("story_id"),
            "timeline_id": metadata.get("timeline_id"),
        },
        generation_plan_id=str(generator_input.get("provenance", {}).get("generation_plan_id") or ""),
        generation_plan_sha256=str(generator_input.get("validation_evidence", {}).get("generation_plan_sha256") or ""),
        inherited_from_skeleton=stable_json_hash(skeleton_coverage) if skeleton_coverage is not None else None,
    )
    output = copy.deepcopy(dict(stage_output))
    output["draft_coverage"] = copy.deepcopy(result.coverage)
    return output, result


def _span_size(spans: Any, content: str) -> tuple[int, list[str], list[tuple[int, int]]]:
    if not isinstance(spans, list):
        return 0, ["output_spans must be a list"], []
    size = 0
    errors: list[str] = []
    normalized: list[tuple[int, int]] = []
    for span in spans:
        if not isinstance(span, dict) or not isinstance(span.get("start"), int) or not isinstance(span.get("end"), int):
            errors.append("output span must have integer start/end")
            continue
        start, end = span["start"], span["end"]
        if start < 0 or end <= start or end > len(content):
            errors.append(f"output span out of bounds: {start}:{end}")
            continue
        normalized.append((start, end))
        size += end - start
    return size, errors, normalized


def _constraint_ids(rows: Any) -> set[str]:
    if not isinstance(rows, list):
        return set()
    return {
        str(row.get("constraint_id"))
        for row in rows
        if isinstance(row, dict) and row.get("constraint_id")
    }


def _validate_common_output(
    generator_input: Mapping[str, Any],
    stage_output: Mapping[str, Any],
    *,
    stage: Literal["skeleton", "rendering"],
    skeleton_coverage: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], list[str], dict[str, str]]:
    content = stage_output.get("content")
    if not isinstance(content, str) or not content.strip():
        raise GeneratorPipelineError(
            f"GENERATOR_{stage.upper()}_INVALID",
            f"{stage}_validation",
            f"{stage} content must be non-empty text",
        )
    expected_meta = _expected_draft_metadata(
        generator_input,
        stage="skeleton" if stage == "skeleton" else "rendered",
        based_on_skeleton=None if stage == "skeleton" else _stable_hash(stage_output.get("based_on_skeleton_content", "")),
    )
    # Rendering metadata is checked against the real skeleton hash by validate_rendering.
    if stage == "skeleton":
        metadata_errors = _validate_draft_metadata(stage_output.get("draft_metadata"), expected_meta)
    else:
        metadata_errors = []
    canonical_output, canonicalization = _canonicalize_stage_coverage(
        generator_input,
        stage_output,
        stage=stage,
        skeleton_coverage=skeleton_coverage,
    )
    coverage = canonical_output["draft_coverage"]
    coverage_validation = validate_draft_coverage(
        coverage,
        generator_input=generator_input,
        draft_text=content,
        stage=stage,
        skeleton_coverage=skeleton_coverage,
    )
    errors = list(metadata_errors)
    codes: dict[str, str] = {}
    for issue in [*canonicalization.issues, *(
        issue for issue in coverage_validation.get("issues", []) if isinstance(issue, Mapping)
    )]:
        if hasattr(issue, "as_dict"):
            issue = issue.as_dict()
        code = str(issue.get("code", "GENERATOR_COVERAGE_CANONICALIZATION_FAILED"))
        path = str(issue.get("path", "draft_coverage"))
        errors.append(f"{path}: {issue.get('message', 'coverage validation failed')}")
        codes[path] = (
            "GENERATOR_C_NODE_RETURNED" if code == "GENERATOR_COVERAGE_C_NODE_RETURNED"
            else "GENERATOR_NODE_COVERAGE_INCOMPLETE" if code in {
                "GENERATOR_COVERAGE_NODES_MISSING",
                "GENERATOR_COVERAGE_REQUIRED_NODE_MISSING",
                "GENERATOR_COVERAGE_DUPLICATE_NODE",
                "GENERATOR_COVERAGE_UNKNOWN_NODE",
            } or (code == "GENERATOR_COVERAGE_PLAN_MISMATCH" and path == "draft_coverage.nodes")
            else code
        )
    declarations = stage_output.get("declarations")
    if not isinstance(declarations, dict):
        errors.append("declarations must be a mapping")
        declarations = {}
    expected_must = _constraint_ids(generator_input.get("execution_contract", {}).get("must_happen", []))
    actual_must = {str(value) for value in declarations.get("must_happen_ids", [])} if isinstance(declarations.get("must_happen_ids"), list) else set()
    if actual_must != expected_must:
        errors.append("must_happen declarations are incomplete")
        codes["must_happen"] = "GENERATOR_NODE_COVERAGE_INCOMPLETE"
    for key in ("introduced_settings", "relationship_changes", "introduced_symbols", "introduced_memories"):
        if declarations.get(key) not in ([], None):
            errors.append(f"unauthorized declaration: {key}")
            codes[key] = "GENERATOR_UNAUTHORIZED_SETTING"
    if declarations.get("workflow_exposed") is not False or any(marker.lower() in content.lower() for marker in WORKFLOW_MARKERS):
        errors.append("draft exposes workflow internals")
        codes["workflow"] = f"GENERATOR_{stage.upper()}_INVALID"
    forbidden_rows = generator_input.get("execution_contract", {}).get("forbidden_reveals", [])
    forbidden_texts = [
        str(row.get("content")) for row in forbidden_rows
        if isinstance(row, dict) and row.get("content")
    ] if isinstance(forbidden_rows, list) else []
    if declarations.get("forbidden_reveals_absent") is not True or any(text in content for text in forbidden_texts):
        errors.append("forbidden reveal appeared")
        codes["forbidden"] = "GENERATOR_FORBIDDEN_REVEAL"
    factual = stage_output.get("factual_events")
    factual_map = {
        str(row.get("plan_node_id")): row.get("event")
        for row in factual if isinstance(row, dict) and row.get("plan_node_id")
    } if isinstance(factual, list) else {}
    nodes = _flatten_plan_nodes(generator_input.get("generation_plan", {}))
    expected_factual = {
        str(node.get("node_id")): node.get("event")
        for node in nodes if node.get("importance") != "C"
    }
    if factual_map != expected_factual:
        errors.append("factual_events do not exactly preserve the generation plan")
        codes["facts"] = f"GENERATOR_{stage.upper()}_INVALID"
    return coverage, dict(declarations), errors, codes


def _error_code(errors: Sequence[str], codes: Mapping[str, str], default: str) -> str:
    priority = (
        "GENERATOR_FORBIDDEN_REVEAL",
        "GENERATOR_UNAUTHORIZED_SETTING",
        "GENERATOR_C_NODE_RETURNED",
        "GENERATOR_B_NODE_EXPANDED",
        "GENERATOR_UNAUTHORIZED_A_ENHANCEMENT",
        "GENERATOR_AVERAGE_WEIGHTING",
        "GENERATOR_BUDGET_VIOLATION",
        # Preserve the established public aggregate code while the structured
        # coverage_validation payload carries the precise v1.0 cause code/path.
        "GENERATOR_NODE_COVERAGE_INCOMPLETE",
        "GENERATOR_COVERAGE_DRAFT_HASH_MISMATCH",
        "GENERATOR_COVERAGE_PLAN_MISMATCH",
        "GENERATOR_COVERAGE_INVALID_SPAN",
        "GENERATOR_COVERAGE_SEMANTIC_DRIFT",
        "GENERATOR_COVERAGE_CANONICALIZATION_FAILED",
        "GENERATOR_COVERAGE_PARSE_FAILED",
        "GENERATOR_COVERAGE_MISSING",
    )
    values = set(codes.values())
    return next((code for code in priority if code in values), default)


def _budget_validation(
    generator_input: Mapping[str, Any],
    coverage: Mapping[str, Any],
    *,
    stage: Literal["skeleton", "rendering"],
    skeleton_coverage: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], list[str], dict[str, str]]:
    plan_nodes, plan_by_id = _plan_node_map(generator_input)
    planned = _node_planned_chars(generator_input)
    rows = coverage.get("nodes", [])
    errors: list[str] = []
    codes: dict[str, str] = {}
    by_node: list[dict[str, Any]] = []
    total_actual = 0
    visible_sizes: list[int] = []
    visible_weights: list[float] = []
    skeleton_rows = {
        str(row.get("plan_node_id")): row
        for row in (skeleton_coverage or {}).get("nodes", [])
        if isinstance(row, Mapping)
    }
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        node_id = str(row.get("plan_node_id"))
        plan = plan_by_id.get(node_id, {})
        actual = int(row.get("actual_size", 0) or 0)
        target = int(planned.get(node_id, 0))
        node_budget = expected_budget(generator_input, plan)
        compression_ratio = float(node_budget["compression_ratio"])
        effective_max_chars = int(node_budget["effective_max_chars"])
        importance = str(plan.get("importance"))
        treatment = str(plan.get("treatment"))
        authorization = _node_authorization(plan)
        if stage == "rendering":
            skeleton_row = skeleton_rows.get(node_id)
            authoritative_budget = compute_rendering_node_budget(
                importance=importance,
                treatment=treatment,
                planned_chars=target,
                effective_max_chars=effective_max_chars,
                skeleton_actual_size=(
                    int(skeleton_row.get("actual_size", 0) or 0)
                    if skeleton_row is not None
                    else None
                ),
                authorization=authorization,
            )
            stage_max_chars = authoritative_budget["rendering_effective_max_chars"]
        else:
            authoritative_budget = compute_planned_node_budget(
                importance=importance,
                treatment=treatment,
                planned_chars=target,
                effective_max_chars=effective_max_chars,
            )
            stage_max_chars = authoritative_budget["planned_effective_max_chars"]
        ratio = round(actual / target, 4) if target else 0.0
        status = "within_budget"
        if stage_max_chars is not None and actual > int(stage_max_chars):
            violation_count = 0
            b_planned_max = authoritative_budget.get("b_planned_growth_max_chars")
            if b_planned_max is not None and actual > int(b_planned_max):
                status = "b_expanded"
                errors.append(f"{node_id}: B node exceeds its budget")
                codes[node_id] = "GENERATOR_B_NODE_EXPANDED"
                violation_count += 1
            if authoritative_budget.get("compression_budget_applies") and actual > effective_max_chars:
                status = "compressed_node_expanded"
                errors.append(f"{node_id}: merge/compress node exceeds its budget")
                codes.setdefault(node_id, "GENERATOR_BUDGET_VIOLATION")
                violation_count += 1
            if stage == "rendering":
                for constraint in authoritative_budget.get("rendering_growth_constraints", []):
                    constraint_max = constraint.get("max_chars")
                    if constraint_max is None or actual <= int(constraint_max):
                        continue
                    status = "rendering_growth_exceeded"
                    policy = str(constraint.get("policy"))
                    if policy == "b_importance":
                        errors.append(f"{node_id}: B node expanded during rendering")
                        codes[node_id] = "GENERATOR_B_NODE_EXPANDED"
                    elif policy == "merge_compress":
                        errors.append(f"{node_id}: merge/compress node expanded during rendering")
                        codes.setdefault(node_id, "GENERATOR_BUDGET_VIOLATION")
                    elif policy == "a_preserve_only":
                        errors.append(f"{node_id}: unauthorized A enhancement")
                        codes[node_id] = "GENERATOR_UNAUTHORIZED_A_ENHANCEMENT"
                    violation_count += 1
            if not violation_count:
                status = "rendering_growth_exceeded" if stage == "rendering" else "planned_budget_exceeded"
                errors.append(f"{node_id}: node exceeds authoritative stage budget")
                codes.setdefault(node_id, "GENERATOR_BUDGET_VIOLATION")
        if importance == "S" and actual < GENERATOR_THRESHOLDS["s_min_visible_chars"]:
            status = "core_not_visible"
            errors.append(f"{node_id}: S core is not visible")
            codes[node_id] = "GENERATOR_BUDGET_VIOLATION"
        if importance != "C" and treatment != "merge" and actual > 0:
            visible_sizes.append(actual)
            visible_weights.append(float(plan.get("relative_weight", 1) or 1))
        total_actual += actual
        by_node.append({
            "node_id": node_id,
            "importance": importance,
            "planned": target,
            "compression_ratio": compression_ratio,
            "effective_max_chars": effective_max_chars,
            "authoritative_budget": authoritative_budget,
            "actual": actual,
            "ratio": ratio,
            "status": status,
        })
    total_target = sum(planned.values())
    if total_actual > total_target * (1 + GENERATOR_THRESHOLDS["total_overflow_tolerance"]):
        errors.append("total draft size exceeds target tolerance")
        codes["total"] = "GENERATOR_BUDGET_VIOLATION"
    if len(visible_sizes) >= 3 and len(set(visible_weights)) > 1:
        average = sum(visible_sizes) / len(visible_sizes)
        spread = (max(visible_sizes) - min(visible_sizes)) / average if average else 0
        if spread <= GENERATOR_THRESHOLDS["average_size_spread"]:
            errors.append("all visible nodes received near-equal output size")
            codes["average"] = "GENERATOR_AVERAGE_WEIGHTING"
    return {
        "total_target": total_target,
        "total_actual": total_actual,
        "tolerance": GENERATOR_THRESHOLDS["total_overflow_tolerance"],
        "by_node": by_node,
        "stage": stage,
    }, errors, codes


def validate_skeleton(
    generator_input: Mapping[str, Any],
    skeleton_output: Mapping[str, Any],
) -> dict[str, Any]:
    input_validation = validate_generator_input(generator_input)
    coverage, declarations, errors, codes = _validate_common_output(
        generator_input, skeleton_output, stage="skeleton"
    )
    budget, budget_errors, budget_codes = _budget_validation(generator_input, coverage, stage="skeleton")
    errors.extend(budget_errors)
    codes.update(budget_codes)
    plan_by_id = _plan_node_map(generator_input)[1]
    rows_by_id = {
        str(row.get("plan_node_id")): row
        for row in coverage.get("nodes", []) if isinstance(row, dict)
    }
    for node_id, plan in plan_by_id.items():
        if plan.get("treatment") != "merge":
            continue
        targets = merge_targets(plan.get("merge_with"))
        left = rows_by_id.get(node_id, {}).get("output_spans")
        if not targets or any(left != rows_by_id.get(target, {}).get("output_spans") for target in targets):
            errors.append(f"{node_id}: merged node does not share its target span")
            codes[node_id] = "GENERATOR_NODE_COVERAGE_INCOMPLETE"
    coverage_report = validate_draft_coverage(
        coverage,
        generator_input=generator_input,
        draft_text=str(skeleton_output.get("content", "")),
        stage="skeleton",
    )
    coverage_issues = [issue for issue in coverage_report.get("issues", []) if isinstance(issue, Mapping)]
    if errors:
        raise GeneratorPipelineError(
            _error_code(errors, codes, "GENERATOR_SKELETON_INVALID"),
            "skeleton_validation",
            "Skeleton validation failed",
            task_id=str(generator_input.get("metadata", {}).get("task_id", "")) or None,
            source_ids=[str(value) for issue in coverage_issues for value in issue.get("source_ids", [])],
            plan_node_ids=[str(value) for issue in coverage_issues for value in issue.get("plan_node_ids", [])],
            attempt=1,
            path=str(coverage_issues[0].get("path")) if coverage_issues else None,
            retryable=any(bool(issue.get("retryable")) for issue in coverage_issues),
            details={
                "errors": errors,
                "budget_validation": budget,
                "coverage_validation": coverage_report,
            },
        )
    clean_coverage = copy.deepcopy(coverage)
    for row in clean_coverage["nodes"]:
        row.pop("_normalized_spans", None)
    return {
        "valid": True,
        "stage": "skeleton",
        "input_validation": input_validation,
        "coverage": clean_coverage,
        "budget_validation": budget,
        "declarations": declarations,
        "content_sha256": _stable_hash(skeleton_output.get("content", "")),
        "rendering_gate": {
            "skeleton_draft_valid": True,
            "skeleton_coverage_valid": True,
            "draft_hash_match": coverage.get("draft_hash") == stable_json_hash(skeleton_output.get("content", "")),
            "generation_plan_valid": True,
            "unresolved_coverage_errors": 0,
        },
        "next_stage": "generator_rendering",
        "rendering_executed": False,
        "stop_reason": "STOP_BEFORE_RENDERING",
    }


def validate_rendering(
    generator_input: Mapping[str, Any],
    skeleton_output: Mapping[str, Any],
    skeleton_validation: Mapping[str, Any],
    rendering_output: Mapping[str, Any],
) -> dict[str, Any]:
    verified_skeleton = validate_skeleton(generator_input, skeleton_output)
    if skeleton_validation.get("valid") is not True:
        raise GeneratorPipelineError(
            "GENERATOR_SKELETON_INVALID",
            "rendering_validation",
            "Stored skeleton validation did not pass",
            task_id=str(generator_input.get("metadata", {}).get("task_id", "")) or None,
        )
    if skeleton_validation.get("content_sha256") != verified_skeleton.get("content_sha256"):
        raise GeneratorPipelineError(
            "GENERATOR_SKELETON_INVALID",
            "rendering_validation",
            "Skeleton content changed after validation",
            task_id=str(generator_input.get("metadata", {}).get("task_id", "")) or None,
        )
    skeleton_coverage = verified_skeleton["coverage"]
    coverage, declarations, errors, codes = _validate_common_output(
        generator_input,
        rendering_output,
        stage="rendering",
        skeleton_coverage=skeleton_coverage,
    )
    expected_metadata = _expected_draft_metadata(
        generator_input,
        stage="rendered",
        based_on_skeleton=_stable_hash(skeleton_output.get("content", "")),
    )
    errors.extend(_validate_draft_metadata(rendering_output.get("draft_metadata"), expected_metadata))
    budget, budget_errors, budget_codes = _budget_validation(
        generator_input,
        coverage,
        stage="rendering",
        skeleton_coverage=skeleton_coverage,
    )
    errors.extend(budget_errors)
    codes.update(budget_codes)
    skeleton_rows = {
        str(row.get("plan_node_id")): row
        for row in skeleton_coverage.get("nodes", []) if isinstance(row, dict)
    }
    rendering_rows = {
        str(row.get("plan_node_id")): row
        for row in coverage.get("nodes", []) if isinstance(row, dict)
    }
    plan_nodes, plan_by_id = _plan_node_map(generator_input)
    invariant_fields = ("plan_node_id", "outline_node_ids", "importance", "treatment", "authorization", "status")
    for node in plan_nodes:
        node_id = str(node.get("node_id"))
        before = skeleton_rows.get(node_id)
        after = rendering_rows.get(node_id)
        if before is None or after is None:
            continue
        if any(before.get(key) != after.get(key) for key in invariant_fields):
            errors.append(f"{node_id}: rendering coverage does not inherit skeleton disposition")
            codes.setdefault(node_id, "GENERATOR_NODE_COVERAGE_INCOMPLETE")
    for node_id, plan in plan_by_id.items():
        if plan.get("treatment") != "merge":
            continue
        targets = merge_targets(plan.get("merge_with"))
        left = rendering_rows.get(node_id, {}).get("output_spans")
        if not targets or any(left != rendering_rows.get(target, {}).get("output_spans") for target in targets):
            errors.append(f"{node_id}: rendering split a merged node")
            codes[node_id] = "GENERATOR_NODE_COVERAGE_INCOMPLETE"
    skeleton_facts = skeleton_output.get("factual_events")
    if rendering_output.get("factual_events") != skeleton_facts:
        errors.append("rendering changed skeleton factual events")
        codes["facts"] = "GENERATOR_RENDERING_INVALID"
    coverage_report = validate_draft_coverage(
        coverage,
        generator_input=generator_input,
        draft_text=str(rendering_output.get("content", "")),
        stage="rendering",
        skeleton_coverage=skeleton_coverage,
    )
    coverage_issues = [issue for issue in coverage_report.get("issues", []) if isinstance(issue, Mapping)]
    if errors:
        raise GeneratorPipelineError(
            _error_code(errors, codes, "GENERATOR_RENDERING_INVALID"),
            "rendering_validation",
            "Rendering validation failed",
            task_id=str(generator_input.get("metadata", {}).get("task_id", "")) or None,
            source_ids=[str(value) for issue in coverage_issues for value in issue.get("source_ids", [])],
            plan_node_ids=[str(value) for issue in coverage_issues for value in issue.get("plan_node_ids", [])],
            attempt=1,
            path=str(coverage_issues[0].get("path")) if coverage_issues else None,
            retryable=any(bool(issue.get("retryable")) for issue in coverage_issues),
            details={"errors": errors, "budget_validation": budget, "coverage_validation": coverage_report},
        )
    clean_coverage = copy.deepcopy(coverage)
    for row in clean_coverage["nodes"]:
        row.pop("_normalized_spans", None)
    return {
        "valid": True,
        "stage": "rendering",
        "skeleton_content_sha256": verified_skeleton["content_sha256"],
        "coverage": clean_coverage,
        "budget_validation": budget,
        "declarations": declarations,
        "content_sha256": _stable_hash(rendering_output.get("content", "")),
        "next_stage": "audit",
        "audit_executed": False,
        "stop_reason": "STOP_BEFORE_AUDIT",
    }


def _generator_attempt_root(library_root: Path, story_id: str, task_id: str) -> Path:
    runtime_root = _ensure_child(story_runtime_root(library_root, story_id), story_root(library_root, story_id), "runtime")
    attempts = _ensure_child(runtime_root / "attempts", runtime_root, "generator attempts")
    task_root = _ensure_child(attempts / task_id, attempts, "generator task attempts")
    target = _ensure_child(task_root / "generator", task_root, "generator attempt evidence")
    target.mkdir(parents=True, exist_ok=True)
    return target


def _write_attempt_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def _write_raw_attempt(path: Path, raw: Any, raw_text: str | None) -> None:
    if raw_text is not None:
        value = {
            "transport": "raw_text",
            "raw_text": raw_text,
            "sha256": hashlib.sha256(raw_text.encode("utf-8")).hexdigest(),
        }
    else:
        value = {
            "transport": "structured_mapping" if isinstance(raw, Mapping) else "text",
            "response": copy.deepcopy(dict(raw)) if isinstance(raw, Mapping) else str(raw),
            "sha256": stable_json_hash(raw),
        }
    _write_attempt_json(path, value)


def _parse_coverage_repair_output(value: Mapping[str, object] | str, stage: Literal["skeleton", "rendering"]) -> dict[str, Any]:
    try:
        parsed = yaml.safe_load(value) if isinstance(value, str) else copy.deepcopy(dict(value))
    except (yaml.YAMLError, TypeError, ValueError) as exc:
        raise GeneratorPipelineError(
            "GENERATOR_COVERAGE_PARSE_FAILED",
            f"{stage}_coverage_repair",
            "coverage repair returned malformed YAML/JSON",
            attempt=2,
            path="draft_coverage",
        ) from exc
    if not isinstance(parsed, dict) or set(parsed) != {"draft_coverage"} or not isinstance(parsed.get("draft_coverage"), dict):
        raise GeneratorPipelineError(
            "GENERATOR_COVERAGE_PARSE_FAILED",
            f"{stage}_coverage_repair",
            "coverage repair must return only the draft_coverage root and no prose",
            attempt=2,
            path="draft_coverage",
        )
    return copy.deepcopy(parsed["draft_coverage"])


def _raise_coverage_validation(
    validation: Mapping[str, Any],
    *,
    generator_input: Mapping[str, Any],
    stage: Literal["skeleton", "rendering"],
    attempt: int,
    repair_failed: bool = False,
) -> None:
    issues = [dict(issue) for issue in validation.get("issues", []) if isinstance(issue, Mapping)]
    first = issues[0] if issues else {
        "code": "GENERATOR_COVERAGE_MISSING",
        "path": "draft_coverage",
        "message": "coverage validation failed",
        "retryable": False,
        "plan_node_ids": [],
        "source_ids": [],
    }
    code = "GENERATOR_COVERAGE_REPAIR_FAILED" if repair_failed else str(first.get("code"))
    if not repair_failed and code in {
        "GENERATOR_COVERAGE_NODES_MISSING",
        "GENERATOR_COVERAGE_REQUIRED_NODE_MISSING",
        "GENERATOR_COVERAGE_DUPLICATE_NODE",
        "GENERATOR_COVERAGE_UNKNOWN_NODE",
    }:
        code = "GENERATOR_NODE_COVERAGE_INCOMPLETE"
    raise GeneratorPipelineError(
        code,
        f"{stage}_coverage_repair" if repair_failed else f"{stage}_validation",
        "Coverage-only repair failed" if repair_failed else "Draft coverage validation failed",
        task_id=str(generator_input.get("metadata", {}).get("task_id", "")) or None,
        retryable=bool(first.get("retryable", False)) and not repair_failed,
        source_ids=[str(value) for issue in issues for value in issue.get("source_ids", [])],
        plan_node_ids=[str(value) for issue in issues for value in issue.get("plan_node_ids", [])],
        attempt=attempt,
        path=str(first.get("path") or "draft_coverage"),
        details={"coverage_validation": copy.deepcopy(dict(validation)), "cause_code": first.get("code")},
    )


def _prepare_stage_coverage(
    library_root: Path,
    *,
    story_id: str,
    generator_input: Mapping[str, Any],
    generator_modules: GeneratorModuleSelection,
    stage_output: Mapping[str, Any],
    stage: Literal["skeleton", "rendering"],
    executor: GeneratorStageExecutor | None,
    attempt_root: Path,
    skeleton_coverage: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    suffix = "" if stage == "skeleton" else "-rendering"
    original_output = copy.deepcopy(dict(stage_output))
    canonical_output, canonicalization = _canonicalize_stage_coverage(
        generator_input,
        original_output,
        stage=stage,
        skeleton_coverage=skeleton_coverage,
    )
    _write_yaml(attempt_root / f"coverage{suffix}-attempt-01.yaml", {
        "stage": stage,
        "draft_coverage": copy.deepcopy(original_output.get("draft_coverage")),
    })
    _write_yaml(attempt_root / f"coverage-canonicalization{suffix}-attempt-01.yaml", {
        "coverage_canonicalization": canonicalization.as_dict(),
    })
    validation = validate_draft_coverage(
        canonical_output["draft_coverage"],
        generator_input=generator_input,
        draft_text=str(canonical_output.get("content", "")),
        stage=stage,
        skeleton_coverage=skeleton_coverage,
    )
    _write_yaml(attempt_root / f"coverage-validation{suffix}-attempt-01.yaml", {"coverage_validation": validation})
    if validation.get("valid") is True:
        return canonical_output, {
            "attempted": False,
            "applied": False,
            "attempt_count": 1,
            "contract_version": COVERAGE_CONTRACT_VERSION,
        }
    supports_repair = bool(getattr(executor, "supports_coverage_repair", False))
    retryable = any(bool(issue.get("retryable")) for issue in validation.get("issues", []) if isinstance(issue, Mapping))
    if not supports_repair or not retryable or executor is None:
        _raise_coverage_validation(validation, generator_input=generator_input, stage=stage, attempt=1)
    repair_input = build_coverage_repair_input(
        generator_input=generator_input,
        stage_output=original_output,
        original_coverage=original_output.get("draft_coverage"),
        canonicalization=canonicalization,
        validation_errors=validation.get("issues", []),
        stage=stage,
        skeleton_coverage=skeleton_coverage,
    )
    _write_yaml(attempt_root / f"coverage-repair-request{suffix}-attempt-02.yaml", {"coverage_repair_input": repair_input})
    repair_stage = f"generator_{stage}_coverage_repair"
    raw_holder: dict[str, Any] = {}
    try:
        raw = executor.run(
            repair_stage,
            generator_modules.system_spec,
            {"coverage_repair_input": repair_input},
            coverage_repair_output_schema(stage),
        )
        raw_holder["raw"] = raw
        raw_holder["raw_text"] = str(getattr(executor, "last_response_text", "")) or None
        _write_raw_attempt(
            attempt_root / f"raw-coverage-repair{suffix}-attempt-02.json",
            raw_holder["raw"],
            raw_holder["raw_text"],
        )
        repaired_coverage = _parse_coverage_repair_output(raw, stage)
    except GeneratorPipelineError as exc:
        raise GeneratorPipelineError(
            "GENERATOR_COVERAGE_REPAIR_FAILED",
            f"{stage}_coverage_repair",
            "coverage-only repair returned an invalid contract",
            task_id=str(generator_input.get("metadata", {}).get("task_id", "")) or None,
            attempt=2,
            path=exc.path or "draft_coverage",
            plan_node_ids=exc.plan_node_ids,
            source_ids=exc.source_ids,
            details={"cause_code": exc.code, "cause": exc.as_dict()},
        ) from exc
    except Exception as exc:
        raise GeneratorPipelineError(
            "GENERATOR_COVERAGE_REPAIR_FAILED",
            f"{stage}_coverage_repair",
            f"coverage-only repair failed: {type(exc).__name__}",
            task_id=str(generator_input.get("metadata", {}).get("task_id", "")) or None,
            attempt=2,
            retryable=bool(getattr(exc, "retryable", False)),
            path="draft_coverage",
        ) from exc
    _write_yaml(attempt_root / f"coverage{suffix}-attempt-02.yaml", {"stage": stage, "draft_coverage": repaired_coverage})
    repaired_raw_output = copy.deepcopy(original_output)
    repaired_raw_output["draft_coverage"] = repaired_coverage
    repaired_output, repaired_canonicalization = _canonicalize_stage_coverage(
        generator_input,
        repaired_raw_output,
        stage=stage,
        skeleton_coverage=skeleton_coverage,
    )
    _write_yaml(attempt_root / f"coverage-canonicalization{suffix}-attempt-02.yaml", {
        "coverage_canonicalization": repaired_canonicalization.as_dict(),
    })
    repaired_validation = validate_draft_coverage(
        repaired_output["draft_coverage"],
        generator_input=generator_input,
        draft_text=str(repaired_output.get("content", "")),
        stage=stage,
        skeleton_coverage=skeleton_coverage,
    )
    invariants = coverage_repair_invariants(
        original_stage_output=original_output,
        repaired_stage_output=repaired_output,
        generation_plan_before=generator_input.get("generation_plan", {}),
        generation_plan_after=generator_input.get("generation_plan", {}),
    )
    _write_yaml(attempt_root / f"coverage-validation{suffix}-attempt-02.yaml", {
        "coverage_validation": repaired_validation,
        "skeleton_invariants": invariants,
    })
    if repaired_validation.get("valid") is not True or invariants.get("valid") is not True:
        _raise_coverage_validation(
            repaired_validation,
            generator_input=generator_input,
            stage=stage,
            attempt=2,
            repair_failed=True,
        )
    return repaired_output, {
        "attempted": True,
        "applied": True,
        "attempt_count": 2,
        "contract_version": COVERAGE_CONTRACT_VERSION,
        "draft_hash_unchanged": not invariants["draft_hash_changed"],
        "generation_plan_unchanged": not invariants["generation_plan_changed"],
        "invariants": invariants,
    }


def _write_final_attempt_artifacts(
    attempt_root: Path,
    *,
    stage: Literal["skeleton", "rendering"],
    stage_output: Mapping[str, Any],
    validation: Mapping[str, Any],
    repair: Mapping[str, Any],
) -> None:
    draft_name = "skeleton-draft.md" if stage == "skeleton" else "rendered-draft.md"
    coverage_name = "draft-coverage-skeleton.yaml" if stage == "skeleton" else "draft-coverage-rendering.yaml"
    validation_name = "skeleton-validation.yaml" if stage == "skeleton" else "rendering-validation.yaml"
    (attempt_root / draft_name).write_text(str(stage_output.get("content", "")), encoding="utf-8")
    _write_yaml(attempt_root / coverage_name, {
        "draft_coverage": copy.deepcopy(stage_output.get("draft_coverage", {})),
        "coverage_repair": copy.deepcopy(dict(repair)),
    })
    _write_yaml(attempt_root / validation_name, {
        f"{stage}_validation": copy.deepcopy(dict(validation)),
        "coverage_repair": copy.deepcopy(dict(repair)),
    })


def _runtime_metadata(artifact_type: str, request: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "status": "runtime",
        "document_type": "runtime_artifact",
        "artifact_type": artifact_type,
        "task_id": request.get("request_id"),
        "story_id": request.get("story_id"),
        "timeline_id": request.get("timeline_id"),
        "volume": request.get("volume"),
        "chapter": request.get("chapter"),
        "scene": request.get("scene"),
    }


def _write_yaml(path: Path, value: Mapping[str, Any]) -> None:
    path.write_text(
        yaml.safe_dump(dict(value), allow_unicode=True, sort_keys=False, width=120),
        encoding="utf-8",
    )


def _draft_markdown(stage_output: Mapping[str, Any]) -> str:
    envelope = yaml.safe_dump(
        {"draft_metadata": copy.deepcopy(stage_output["draft_metadata"])},
        allow_unicode=True,
        sort_keys=False,
        width=120,
    ).rstrip()
    return f"---\n{envelope}\n---\n\n{stage_output['content'].rstrip()}\n"


def _parse_draft_markdown(path: Path) -> tuple[dict[str, Any], str]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise GeneratorPipelineError("GENERATOR_INPUT_INVALID", "runtime_validation", f"Cannot read draft: {path}") from exc
    if not text.startswith("---\n"):
        raise GeneratorPipelineError("GENERATOR_INPUT_INVALID", "runtime_validation", f"Draft envelope missing: {path}")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise GeneratorPipelineError("GENERATOR_INPUT_INVALID", "runtime_validation", f"Draft envelope malformed: {path}")
    try:
        envelope = yaml.safe_load(text[4:end])
    except yaml.YAMLError as exc:
        raise GeneratorPipelineError("GENERATOR_INPUT_INVALID", "runtime_validation", f"Draft envelope invalid: {path}") from exc
    if not isinstance(envelope, dict) or not isinstance(envelope.get("draft_metadata"), dict):
        raise GeneratorPipelineError("GENERATOR_INPUT_INVALID", "runtime_validation", f"draft_metadata missing: {path}")
    return copy.deepcopy(envelope["draft_metadata"]), text[end + 5:].lstrip("\n").rstrip("\n")


def _coverage_runtime_value(
    request: Mapping[str, Any],
    *,
    skeleton_output: Mapping[str, Any],
    skeleton_validation: Mapping[str, Any],
    skeleton_repair: Mapping[str, Any] | None = None,
    rendering_output: Mapping[str, Any] | None = None,
    rendering_validation: Mapping[str, Any] | None = None,
    rendering_repair: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    def stage_value(
        output: Mapping[str, Any],
        validation: Mapping[str, Any],
        repair: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        return {
            "coverage": copy.deepcopy(validation["coverage"]),
            "budget_validation": copy.deepcopy(validation["budget_validation"]),
            "declarations": copy.deepcopy(output["declarations"]),
            "factual_events": copy.deepcopy(output["factual_events"]),
            "coverage_repair": copy.deepcopy(dict(repair or {})),
        }
    return {
        "metadata": _runtime_metadata("draft_coverage", request),
        "draft_coverage": {
            "task_id": request.get("request_id"),
            "skeleton": stage_value(skeleton_output, skeleton_validation, skeleton_repair),
            "rendering": stage_value(rendering_output, rendering_validation, rendering_repair)
            if rendering_output is not None and rendering_validation is not None else None,
        },
    }


def _executor_provenance(executor: GeneratorStageExecutor | None) -> dict[str, Any]:
    return {
        "backend": str(getattr(executor, "backend_name", type(executor).__name__ if executor is not None else "unconfigured")),
        "deterministic_test_backend": bool(getattr(executor, "is_test_backend", False)),
        "real_stage_execution": executor is not None and not bool(getattr(executor, "is_test_backend", False)),
    }


def _stage_runtime_value(
    request: Mapping[str, Any],
    *,
    stage: Literal["skeleton", "rendered"],
    executor: GeneratorStageExecutor | None,
    coverage_repair: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    rendered = stage == "rendered"
    return {
        "metadata": _runtime_metadata("generator_stage", request),
        "generator_stage": {
            "task_id": request.get("request_id"),
            "status": "passed",
            "stage": stage,
            "stage_order": list(RENDERING_STAGE_ORDER if rendered else SKELETON_STAGE_ORDER),
            "next_stage": "audit" if rendered else "generator_rendering",
            "rendering_executed": rendered,
            "audit_executed": False,
            "stop_reason": "STOP_BEFORE_AUDIT" if rendered else "STOP_BEFORE_RENDERING",
            "executor": _executor_provenance(executor),
            "coverage_repair": copy.deepcopy(dict(coverage_repair or {})),
        },
    }


def _validate_runtime_identity(metadata: Mapping[str, Any], request: Mapping[str, Any], artifact: str) -> None:
    expected = _runtime_metadata(str(metadata.get("artifact_type") or artifact), request)
    keys = ("status", "document_type", "task_id", "story_id", "timeline_id", "volume", "chapter", "scene")
    if any(metadata.get(key) != expected.get(key) for key in keys):
        raise GeneratorPipelineError(
            "GENERATOR_IDENTITY_MISMATCH",
            "runtime_validation",
            f"Runtime identity mismatch: {artifact}",
            task_id=str(request.get("request_id", "")) or None,
        )


def _load_generator_yaml(root: Path, filename: str, key: str, request: Mapping[str, Any]) -> dict[str, Any]:
    metadata, payload = _load_runtime_payload(_ensure_child(root / filename, root, filename, must_exist=True), key)
    _validate_runtime_identity(metadata, request, filename)
    return payload


def _load_stage_output(
    root: Path,
    request: Mapping[str, Any],
    *,
    stage: Literal["skeleton", "rendering"],
) -> dict[str, Any]:
    metadata, content = _parse_draft_markdown(
        _ensure_child(root / ("skeleton-draft.md" if stage == "skeleton" else "rendered-draft.md"), root, f"{stage} draft", must_exist=True)
    )
    coverage_value = _load_generator_yaml(root, "draft-coverage.yaml", "draft_coverage", request)
    stage_value = coverage_value.get(stage)
    if not isinstance(stage_value, dict):
        raise GeneratorPipelineError("GENERATOR_NODE_COVERAGE_INCOMPLETE", "runtime_validation", f"{stage} coverage missing")
    return {
        "draft_metadata": metadata,
        "content": content,
        "draft_coverage": copy.deepcopy(stage_value.get("coverage")),
        "declarations": copy.deepcopy(stage_value.get("declarations")),
        "factual_events": copy.deepcopy(stage_value.get("factual_events")),
    }


def _assert_persistent_unchanged(
    before: Any,
    after: Any,
    *,
    task_id: str,
    stage: str,
) -> None:
    if before.digest != after.digest:
        raise GeneratorPipelineError(
            "GENERATOR_PERSISTENT_WRITE",
            stage,
            "Generator modified protected story data or an index",
            task_id=task_id,
            details={"before": before.digest, "after": after.digest},
        )


def _atomic_write_generator_runtime(
    library_root: Path,
    *,
    request: Mapping[str, Any],
    generator_input_wrapper: Mapping[str, Any],
    generator_modules: GeneratorModuleSelection,
    skeleton_output: Mapping[str, Any],
    skeleton_validation: Mapping[str, Any],
    skeleton_repair: Mapping[str, Any] | None,
    executor: GeneratorStageExecutor | None,
    rendering_output: Mapping[str, Any] | None = None,
    rendering_validation: Mapping[str, Any] | None = None,
    rendering_repair: Mapping[str, Any] | None = None,
) -> Path:
    story_id = str(request.get("story_id", ""))
    runtime_root = _ensure_child(story_runtime_root(library_root, story_id), story_root(library_root, story_id), "runtime")
    target = _ensure_child(planning_current_task_root(library_root, story_id), runtime_root, "current-task", must_exist=True)
    for filename in PLANNING_ARTIFACT_FILES:
        _ensure_child(target / filename, target, filename, must_exist=True)
    token = uuid.uuid4().hex
    staging = _ensure_child(runtime_root / f".generator-{token}", runtime_root, "generator staging")
    backup = _ensure_child(runtime_root / f".generator-backup-{token}", runtime_root, "generator backup")
    rendered = rendering_output is not None and rendering_validation is not None
    try:
        shutil.copytree(target, staging)
        if not rendered:
            for filename in GENERATOR_RUNTIME_FILES:
                candidate = staging / filename
                if candidate.exists():
                    candidate.unlink()
        else:
            for filename in ("rendered-draft.md", "rendering-validation.yaml", "draft-coverage.yaml", "generator-stage.yaml"):
                candidate = staging / filename
                if candidate.exists():
                    candidate.unlink()
        runtime_meta = _runtime_metadata("generator_input", request)
        if not rendered:
            _write_yaml(staging / "generator-input.yaml", {"metadata": runtime_meta, **copy.deepcopy(dict(generator_input_wrapper))})
            _write_yaml(staging / "generator-module-selection.yaml", {
                "metadata": _runtime_metadata("generator_module_selection", request),
                **generator_modules.as_dict(),
            })
            (staging / "skeleton-draft.md").write_text(_draft_markdown(skeleton_output), encoding="utf-8")
            _write_yaml(staging / "skeleton-validation.yaml", {
                "metadata": _runtime_metadata("skeleton_validation", request),
                "skeleton_validation": copy.deepcopy(dict(skeleton_validation)),
            })
        else:
            (staging / "rendered-draft.md").write_text(_draft_markdown(rendering_output), encoding="utf-8")
            _write_yaml(staging / "rendering-validation.yaml", {
                "metadata": _runtime_metadata("rendering_validation", request),
                "rendering_validation": copy.deepcopy(dict(rendering_validation)),
            })
        _write_yaml(staging / "draft-coverage.yaml", _coverage_runtime_value(
            request,
            skeleton_output=skeleton_output,
            skeleton_validation=skeleton_validation,
            skeleton_repair=skeleton_repair,
            rendering_output=rendering_output,
            rendering_validation=rendering_validation,
            rendering_repair=rendering_repair,
        ))
        _write_yaml(staging / "generator-stage.yaml", _stage_runtime_value(
            request,
            stage="rendered" if rendered else "skeleton",
            executor=executor,
            coverage_repair=rendering_repair if rendered else skeleton_repair,
        ))
        required = [
            "generator-input.yaml",
            "generator-module-selection.yaml",
            "skeleton-draft.md",
            "draft-coverage.yaml",
            "skeleton-validation.yaml",
            "generator-stage.yaml",
        ]
        if rendered:
            required.extend(("rendered-draft.md", "rendering-validation.yaml"))
        for filename in required:
            candidate = _ensure_child(staging / filename, staging, filename, must_exist=True)
            if candidate.suffix == ".yaml":
                loaded = yaml.safe_load(candidate.read_text(encoding="utf-8"))
                if not isinstance(loaded, dict):
                    raise GeneratorPipelineError("GENERATOR_PERSISTENT_WRITE", "runtime", f"Invalid staged YAML: {filename}")
            else:
                _parse_draft_markdown(candidate)
        os.replace(target, backup)
        try:
            os.replace(staging, target)
        except Exception:
            os.replace(backup, target)
            raise
        shutil.rmtree(backup)
    except Exception:
        if staging.exists():
            shutil.rmtree(staging)
        if backup.exists() and not target.exists():
            os.replace(backup, target)
        elif backup.exists():
            shutil.rmtree(backup)
        raise
    return target


def _select_generator_context(
    library_root: Path,
    index_root: Path,
    handoff: GeneratorPlanningHandoff,
) -> tuple[GeneratorModuleSelection, StageModuleSelection]:
    request = handoff.request
    generator_modules = select_generator_specs(
        library_root,
        index_root,
        story_id=str(request["story_id"]),
        timeline_id=str(request["timeline_id"]),
        task_type=str(request.get("task_type") or "chapter"),
        scene_types=[str(value) for value in request.get("scene_types", [])],
    )
    style_modules = select_active_modules(
        library_root,
        story_id=str(request["story_id"]),
        timeline_id=str(request["timeline_id"]),
        module_type="style_audit",
    )
    if not style_modules.documents:
        raise GeneratorPipelineError(
            "GENERATOR_INPUT_INVALID",
            "generator_spec_selection",
            "Mandatory Style Audit modules are missing",
            task_id=handoff.task_id,
        )
    return generator_modules, style_modules


def inspect_generator(
    library_root: Path,
    index_root: Path,
    *,
    story_id: str,
) -> dict[str, Any]:
    handoff = load_generator_planning_handoff(library_root, index_root, story_id=story_id)
    generator_modules, style_modules = _select_generator_context(library_root, index_root, handoff)
    generator_input_wrapper = build_generator_input(handoff, generator_modules, style_modules)
    runtime_root = planning_current_task_root(library_root, story_id)
    return {
        "generator_inspection": {
            "task_identity": copy.deepcopy(handoff.request),
            "planning_contract_status": "passed",
            "planning_plan_status": "passed",
            "selected_generator_specs": generator_modules.document_ids,
            "selected_style_audits": style_modules.document_ids,
            "generator_input_validation": validate_generator_input(generator_input_wrapper["generator_input"], handoff=handoff),
            "runtime_targets": [str(runtime_root / filename) for filename in GENERATOR_RUNTIME_FILES],
            "executor": {
                "configured": False,
                "production_fake_available": False,
                "supported_stages": [
                    "generator_skeleton",
                    "generator_skeleton_coverage_repair",
                    "generator_rendering",
                    "generator_rendering_coverage_repair",
                ],
            },
            "model_called": False,
            "runtime_written": False,
            "audit_executed": False,
        }
    }


def run_generator_skeleton_pipeline(
    library_root: Path,
    index_root: Path,
    *,
    story_id: str,
    executor: GeneratorStageExecutor | None,
    write_runtime: bool = False,
    approved_samples: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    handoff = load_generator_planning_handoff(library_root, index_root, story_id=story_id)
    generator_modules, style_modules = _select_generator_context(library_root, index_root, handoff)
    generator_input_wrapper = build_generator_input(
        handoff,
        generator_modules,
        style_modules,
        approved_samples=approved_samples,
    )
    validation_input = validate_generator_input(generator_input_wrapper["generator_input"], handoff=handoff)
    before = snapshot_persistent_state(library_root, index_root, story_id)
    attempt_root = _generator_attempt_root(library_root, story_id, handoff.task_id)
    skeleton_output = run_skeleton_stage(
        executor,
        generator_modules,
        generator_input_wrapper,
        raw_capture=lambda raw, raw_text: _write_raw_attempt(
            attempt_root / "raw-skeleton-response-attempt-01.json", raw, raw_text
        ),
    )
    _write_yaml(attempt_root / "parsed-skeleton-output-attempt-01.yaml", {
        "skeleton_output": copy.deepcopy(skeleton_output),
    })
    (attempt_root / "skeleton-draft-attempt-01.md").write_text(
        str(skeleton_output.get("content", "")), encoding="utf-8"
    )
    skeleton_output, coverage_repair = _prepare_stage_coverage(
        library_root,
        story_id=story_id,
        generator_input=generator_input_wrapper["generator_input"],
        generator_modules=generator_modules,
        stage_output=skeleton_output,
        stage="skeleton",
        executor=executor,
        attempt_root=attempt_root,
    )
    validation = validate_skeleton(generator_input_wrapper["generator_input"], skeleton_output)
    _write_final_attempt_artifacts(
        attempt_root,
        stage="skeleton",
        stage_output=skeleton_output,
        validation=validation,
        repair=coverage_repair,
    )
    after_execution = snapshot_persistent_state(library_root, index_root, story_id)
    _assert_persistent_unchanged(before, after_execution, task_id=handoff.task_id, stage="skeleton_persistence_guard")
    result = {
        "generator_skeleton_result": {
            "task_identity": copy.deepcopy(handoff.request),
            "generator_module_selection": generator_modules.as_dict()["generator_module_selection"],
            "generator_input": copy.deepcopy(generator_input_wrapper["generator_input"]),
            "skeleton_output": copy.deepcopy(skeleton_output),
            "validation": validation,
            "coverage_repair": coverage_repair,
            "input_validation": validation_input,
            "next_stage": "generator_rendering",
            "rendering_executed": False,
            "audit_executed": False,
            "stop_reason": "STOP_BEFORE_RENDERING",
            "executor": _executor_provenance(executor),
        }
    }
    if write_runtime:
        runtime_path = _atomic_write_generator_runtime(
            library_root,
            request=handoff.request,
            generator_input_wrapper=generator_input_wrapper,
            generator_modules=generator_modules,
            skeleton_output=skeleton_output,
            skeleton_validation=validation,
            skeleton_repair=coverage_repair,
            executor=executor,
        )
        result["generator_skeleton_result"]["runtime_path"] = str(runtime_path)
    after_runtime = snapshot_persistent_state(library_root, index_root, story_id)
    _assert_persistent_unchanged(before, after_runtime, task_id=handoff.task_id, stage="skeleton_runtime_guard")
    return result


def _load_generator_runtime_context(
    library_root: Path,
    index_root: Path,
    *,
    story_id: str,
) -> tuple[
    GeneratorPlanningHandoff,
    GeneratorModuleSelection,
    StageModuleSelection,
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
]:
    handoff = load_generator_planning_handoff(library_root, index_root, story_id=story_id)
    generator_modules, style_modules = _select_generator_context(library_root, index_root, handoff)
    root = handoff.root
    generator_input = _load_generator_yaml(root, "generator-input.yaml", "generator_input", handoff.request)
    expected_wrapper = build_generator_input(
        handoff,
        generator_modules,
        style_modules,
        approved_samples=generator_input.get("approved_samples", []),
    )
    if generator_input != expected_wrapper["generator_input"]:
        raise GeneratorPipelineError(
            "GENERATOR_INPUT_INVALID",
            "runtime_validation",
            "Runtime generator_input differs from the current Planning handoff or active modules",
            task_id=handoff.task_id,
        )
    selection = _load_generator_yaml(root, "generator-module-selection.yaml", "generator_module_selection", handoff.request)
    selected_ids = [row.get("document_id") for row in selection.get("selected", []) if isinstance(row, dict)]
    if selected_ids != generator_modules.document_ids:
        raise GeneratorPipelineError(
            "GENERATOR_SPEC_CONFLICT",
            "runtime_validation",
            "Runtime Generator module selection is stale",
            task_id=handoff.task_id,
        )
    skeleton_output = _load_stage_output(root, handoff.request, stage="skeleton")
    stored_validation = _load_generator_yaml(root, "skeleton-validation.yaml", "skeleton_validation", handoff.request)
    verified_validation = validate_skeleton(generator_input, skeleton_output)
    if stored_validation != verified_validation:
        raise GeneratorPipelineError(
            "GENERATOR_SKELETON_INVALID",
            "runtime_validation",
            "Stored skeleton validation is stale or altered",
            task_id=handoff.task_id,
        )
    return handoff, generator_modules, style_modules, generator_input, skeleton_output, stored_validation


def run_generator_rendering_pipeline(
    library_root: Path,
    index_root: Path,
    *,
    story_id: str,
    executor: GeneratorStageExecutor | None,
    write_runtime: bool = False,
) -> dict[str, Any]:
    handoff, generator_modules, _, generator_input, skeleton_output, skeleton_validation = _load_generator_runtime_context(
        library_root, index_root, story_id=story_id
    )
    before = snapshot_persistent_state(library_root, index_root, story_id)
    attempt_root = _generator_attempt_root(library_root, story_id, handoff.task_id)
    rendering_output = run_rendering_stage(
        executor,
        generator_modules,
        {"generator_input": generator_input},
        skeleton_output,
        skeleton_validation,
        raw_capture=lambda raw, raw_text: _write_raw_attempt(
            attempt_root / "raw-rendering-response-attempt-01.json", raw, raw_text
        ),
    )
    _write_yaml(attempt_root / "parsed-rendering-output-attempt-01.yaml", {
        "rendering_output": copy.deepcopy(rendering_output),
    })
    (attempt_root / "rendered-draft-attempt-01.md").write_text(
        str(rendering_output.get("content", "")), encoding="utf-8"
    )
    rendering_output, coverage_repair = _prepare_stage_coverage(
        library_root,
        story_id=story_id,
        generator_input=generator_input,
        generator_modules=generator_modules,
        stage_output=rendering_output,
        stage="rendering",
        executor=executor,
        attempt_root=attempt_root,
        skeleton_coverage=skeleton_validation["coverage"],
    )
    validation = validate_rendering(generator_input, skeleton_output, skeleton_validation, rendering_output)
    _write_final_attempt_artifacts(
        attempt_root,
        stage="rendering",
        stage_output=rendering_output,
        validation=validation,
        repair=coverage_repair,
    )
    after_execution = snapshot_persistent_state(library_root, index_root, story_id)
    _assert_persistent_unchanged(before, after_execution, task_id=handoff.task_id, stage="rendering_persistence_guard")
    result = {
        "generator_rendering_result": {
            "task_identity": copy.deepcopy(handoff.request),
            "rendering_output": copy.deepcopy(rendering_output),
            "validation": validation,
            "coverage_repair": coverage_repair,
            "next_stage": "audit",
            "audit_executed": False,
            "stop_reason": "STOP_BEFORE_AUDIT",
            "executor": _executor_provenance(executor),
        }
    }
    if write_runtime:
        coverage_runtime = _load_generator_yaml(
            handoff.root, "draft-coverage.yaml", "draft_coverage", handoff.request
        )
        skeleton_repair = coverage_runtime.get("skeleton", {}).get("coverage_repair", {})
        runtime_path = _atomic_write_generator_runtime(
            library_root,
            request=handoff.request,
            generator_input_wrapper={"generator_input": generator_input},
            generator_modules=generator_modules,
            skeleton_output=skeleton_output,
            skeleton_validation=skeleton_validation,
            skeleton_repair=skeleton_repair if isinstance(skeleton_repair, Mapping) else {},
            executor=executor,
            rendering_output=rendering_output,
            rendering_validation=validation,
            rendering_repair=coverage_repair,
        )
        result["generator_rendering_result"]["runtime_path"] = str(runtime_path)
    after_runtime = snapshot_persistent_state(library_root, index_root, story_id)
    _assert_persistent_unchanged(before, after_runtime, task_id=handoff.task_id, stage="rendering_runtime_guard")
    return result


def validate_generator_input_runtime(
    library_root: Path,
    index_root: Path,
    *,
    story_id: str,
) -> dict[str, Any]:
    handoff = load_generator_planning_handoff(library_root, index_root, story_id=story_id)
    generator_input = _load_generator_yaml(handoff.root, "generator-input.yaml", "generator_input", handoff.request)
    return {"generator_input_validation": validate_generator_input(generator_input, handoff=handoff)}


def validate_generator_skeleton_runtime(
    library_root: Path,
    index_root: Path,
    *,
    story_id: str,
) -> dict[str, Any]:
    handoff, _, _, generator_input, skeleton_output, stored = _load_generator_runtime_context(
        library_root, index_root, story_id=story_id
    )
    stage = _load_generator_yaml(handoff.root, "generator-stage.yaml", "generator_stage", handoff.request)
    if stage.get("stage") not in {"skeleton", "rendered"}:
        raise GeneratorPipelineError("GENERATOR_SKELETON_INVALID", "runtime_validation", "Generator stage is invalid")
    return {"skeleton_validation": stored}


def validate_generator_rendering_runtime(
    library_root: Path,
    index_root: Path,
    *,
    story_id: str,
) -> dict[str, Any]:
    handoff, _, _, generator_input, skeleton_output, skeleton_validation = _load_generator_runtime_context(
        library_root, index_root, story_id=story_id
    )
    rendering_output = _load_stage_output(handoff.root, handoff.request, stage="rendering")
    stored = _load_generator_yaml(handoff.root, "rendering-validation.yaml", "rendering_validation", handoff.request)
    verified = validate_rendering(generator_input, skeleton_output, skeleton_validation, rendering_output)
    if stored != verified:
        raise GeneratorPipelineError(
            "GENERATOR_RENDERING_INVALID",
            "runtime_validation",
            "Stored rendering validation is stale or altered",
            task_id=handoff.task_id,
        )
    stage = _load_generator_yaml(handoff.root, "generator-stage.yaml", "generator_stage", handoff.request)
    if stage.get("stage") != "rendered" or stage.get("stop_reason") != "STOP_BEFORE_AUDIT" or stage.get("audit_executed") is not False:
        raise GeneratorPipelineError(
            "GENERATOR_RENDERING_INVALID",
            "runtime_validation",
            "Runtime did not stop before Audit",
            task_id=handoff.task_id,
        )
    return {"rendering_validation": stored, "generator_stage": stage}
