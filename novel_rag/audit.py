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
from typing import Any, Literal, Mapping, Protocol, Sequence

import yaml

from .documents import AUDIT_DIMENSIONS as DOCUMENT_AUDIT_DIMENSIONS
from .documents import RagDocument, read_yaml_mapping, registry_values
from .generator import (
    GeneratorPipelineError,
    GeneratorPlanningHandoff,
    _load_generator_runtime_context,
    _load_generator_yaml,
    _load_stage_output,
    _stable_hash,
    validate_generator_input,
    validate_generator_rendering_runtime,
    validate_rendering,
)
from .index import SqliteIndex
from .layout import (
    AUDIT_ARTIFACT_FILES,
    SHARED_STORY_ID,
    SHARED_TIMELINE_ID,
    planning_current_task_root,
    shared_index_path,
    shared_root,
    story_index_path,
    story_registry_root,
    story_root,
    story_runtime_root,
)
from .planning import StageModuleSelection, snapshot_persistent_state
from .service import load_valid_documents
from .outline import ensure_within_workspace


AUDIT_DIMENSIONS = tuple(DOCUMENT_AUDIT_DIMENSIONS)
AUDIT_BASE_IDS = {
    "audit-master",
    "audit-ruler-compliance",
    "audit-outline-canon",
    "audit-continuity",
    "audit-character",
    "audit-judgment-execution",
    "audit-structure",
    "audit-style",
    "audit-wording",
}
AUDIT_RUNTIME_FILES = AUDIT_ARTIFACT_FILES
AUDIT_SEVERITIES = ("critical", "major", "moderate", "minor", "cosmetic")
SEVERITY_RANK = {value: index for index, value in enumerate(AUDIT_SEVERITIES)}
AUDIT_FALLBACKS = ("ruler", "judgment", "generator_skeleton", "generator_rendering", "local_revision", "none")
FALLBACK_RANK = {value: index for index, value in enumerate(AUDIT_FALLBACKS)}
AUDIT_CHECK_MODES = ("static", "semantic", "hybrid")
AUDIT_EVIDENCE_FIELDS = ("draft_spans", "source_ids", "plan_node_ids", "contract_items")
AUDIT_ISSUE_NONEMPTY_FIELDS = ("code", "title", "description", "expected", "actual", "affected_scope", "fix_scope")
AUDIT_ISSUE_REQUIRED_FIELDS = (
    "issue_id",
    "dimension",
    "severity",
    "check_mode",
    "code",
    "title",
    "description",
    "evidence",
    "source_trace",
    "expected",
    "actual",
    "affected_scope",
    "fix_scope",
    "auto_fix_allowed",
    "fallback_stage",
    "blocks_release",
    "dependencies",
)
AUDIT_ISSUE_OPTIONAL_FIELDS = ("root_cause_id",)
AUDIT_ISSUE_CONTRACT_VERSION = "audit-issue-v1.0"
AUDIT_ISSUE_COMPATIBILITY_ALIASES = {"fallback": "fallback_stage"}
AUDIT_REPORT_CONTRACT_VERSION = "audit-report-v1.0"
AUDIT_REPORT_REQUIRED_FIELDS = ("metadata", "summary", "dimension_results", "issues", "completion")
AUDIT_REPORT_METADATA_REQUIRED_FIELDS = (
    "task_id", "audit_run_id", "status", "result", "highest_severity", "created_at"
)
AUDIT_REPORT_RESULTS = ("pass", "pass_with_warnings", "fail")
AUDIT_DIMENSION_STATUSES = AUDIT_REPORT_RESULTS
AUDIT_DIMENSION_RESULT_REQUIRED_FIELDS = (
    "dimension", "status", "checks_total", "checks_passed", "issues"
)
AUDIT_SUMMARY_REQUIRED_FIELDS = (
    "issue_count", "blocking_count", "rerun_required", "recommended_fallback_stage"
)
AUDIT_COMPLETION_REQUIRED_FIELDS = (
    "mandatory_checks_complete", "unresolved_critical", "unresolved_major", "release_allowed"
)
AUDIT_OUTER_FIELD_ALIASES = {
    "dimension_results[].result": "dimension_results[].status",
    "dimension_results[].issue_ids": "dimension_results[].issues",
    "summary.total_issues": "summary.issue_count",
    "summary.blocking_issue_count": "summary.blocking_count",
}
AUDIT_RESULT_VALUE_ALIASES = {
    "passed": "pass",
    "passed_with_warnings": "pass_with_warnings",
    "failed": "fail",
}
SCOPE_RANK = {"global": 0, "dimension": 0, "story": 1, "timeline": 2, "task": 3, "scene": 4}
PRIORITY_RANK = {"lowest": 0, "low": 1, "normal": 2, "high": 3, "highest": 4, "registry": 0}
FACTUAL_DIMENSIONS = {
    "ruler_compliance", "outline_canon", "continuity", "character", "judgment_execution"
}


class AuditPipelineError(RuntimeError):
    def __init__(
        self,
        code: str,
        stage: str,
        message: str,
        *,
        task_id: str | None = None,
        retryable: bool = False,
        source_ids: Sequence[str] | None = None,
        details: Mapping[str, Any] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.stage = stage
        self.task_id = task_id
        self.retryable = retryable
        self.source_ids = tuple(str(value) for value in (source_ids or ()))
        self.details = dict(details or {})

    def as_dict(self) -> dict[str, Any]:
        return {
            "audit_error": {
                "code": self.code,
                "stage": self.stage,
                "message": str(self),
                "task_id": self.task_id,
                "retryable": self.retryable,
                "source_ids": list(self.source_ids),
                "details": copy.deepcopy(self.details),
            }
        }


class AuditExecutorFailure(RuntimeError):
    def __init__(self, kind: str, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.kind = kind
        self.retryable = retryable


class AuditStageExecutor(Protocol):
    def run(
        self,
        stage: Literal["audit"],
        system_spec: str,
        payload: Mapping[str, object],
        output_schema: Mapping[str, object],
    ) -> Mapping[str, object] | str: ...


@dataclass(frozen=True)
class AuditModuleSelection:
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
            "audit_module_selection": {
                "identity": copy.deepcopy(self.identity),
                "selected": copy.deepcopy(list(self.selected)),
                "excluded": copy.deepcopy(list(self.excluded)),
                "conflicts": copy.deepcopy(list(self.conflicts)),
            }
        }


def _ensure_child(path: Path, parent: Path, label: str, *, must_exist: bool = False) -> Path:
    target = ensure_within_workspace(path)
    root = ensure_within_workspace(parent)
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise AuditPipelineError("WORKSPACE_VIOLATION", "workspace", f"{label} 越界: {target}") from exc
    if must_exist and not target.exists():
        raise AuditPipelineError("AUDIT_INPUT_INVALID", "workspace", f"{label} 不存在: {target}")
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


def _matches_audit(document: RagDocument, task_type: str, scene_types: Sequence[str]) -> tuple[bool, str]:
    metadata = document.metadata
    requested_scenes = {str(value) for value in scene_types if value}
    tasks = _selector_values(metadata.get("task_type"))
    scenes = _selector_values(metadata.get("scene_type"))
    if "all" not in tasks and task_type not in tasks:
        return False, "task_type 不匹配"
    if "all" not in scenes and not (requested_scenes & scenes):
        return False, "scene_type 不匹配"
    audit = document.body.get("audit", {}) if isinstance(document.body, dict) else {}
    applicable = audit.get("applicable_when", {}) if isinstance(audit, dict) else {}
    if isinstance(applicable, dict):
        body_tasks = _selector_values(applicable.get("task_types"))
        body_scenes = _selector_values(applicable.get("scene_types"))
        if "all" not in body_tasks and task_type not in body_tasks:
            return False, "applicable_when.task_types 不匹配"
        if "all" not in body_scenes and not (requested_scenes & body_scenes):
            return False, "applicable_when.scene_types 不匹配"
    return True, "selector 精确匹配"


def _selection_record(document: RagDocument, reason: str) -> dict[str, Any]:
    metadata = document.metadata
    return {
        "document_id": document.document_id,
        "audit_id": metadata.get("audit_id"),
        "version": metadata.get("version"),
        "dimension": metadata.get("dimension"),
        "scope": metadata.get("audit_scope"),
        "task_type": metadata.get("task_type"),
        "scene_type": metadata.get("scene_type"),
        "priority": metadata.get("priority"),
        "enforcement": metadata.get("enforcement"),
        "source_path": str(document.path.resolve()),
        "reason": reason,
    }


def validate_audit_specs(library_root: Path, *, story_id: str | None = None) -> dict[str, Any]:
    documents, issues = load_valid_documents(library_root, story_id=story_id, include_shared=True)
    audits = [document for document in documents if document.metadata.get("document_type") == "audit_spec"]
    relevant = [
        f"{issue.path}: {issue.message}" for issue in issues
        if "audit" in " ".join(part.lower() for part in issue.path.parts)
        or "audit" in issue.message.lower()
    ]
    active = [document for document in audits if document.metadata.get("status") == "active"]
    return {
        "audit_spec_validation": {
            "valid": not relevant,
            "documents": len(audits),
            "active": len(active),
            "document_ids": [document.document_id for document in audits],
            "errors": relevant,
        }
    }


def _indexed_audit_ids(index_root: Path, story_id: str, timeline_id: str) -> set[str]:
    result: set[str] = set()
    shared_path = shared_index_path(index_root)
    if shared_path.is_file():
        result.update(row.document_id for row in SqliteIndex(shared_path).filter_documents(
            SHARED_STORY_ID, SHARED_TIMELINE_ID, document_type="audit_spec", statuses=["active"]
        ))
    story_path = story_index_path(index_root, story_id)
    if story_path.is_file():
        result.update(row.document_id for row in SqliteIndex(story_path).filter_documents(
            story_id, timeline_id, document_type="audit_spec", statuses=["active"]
        ))
    return result


def select_audit_specs(
    library_root: Path,
    index_root: Path,
    *,
    story_id: str,
    timeline_id: str,
    task_type: str,
    scene_types: Sequence[str] = (),
) -> AuditModuleSelection:
    stories, timelines = registry_values(library_root)
    if story_id not in stories or (story_id, timeline_id) not in timelines:
        raise AuditPipelineError("AUDIT_IDENTITY_MISMATCH", "audit_spec_selection", f"未注册作品/世界线: {story_id}/{timeline_id}")
    module_map = read_yaml_mapping(story_registry_root(library_root, story_id) / "module-map.yaml").get("modules", [])
    rows = [row for row in module_map if isinstance(row, dict)
            and row.get("story_id") == story_id and row.get("timeline_id") == timeline_id
            and row.get("module_type") == "audit_spec"] if isinstance(module_map, list) else []
    if not rows:
        defaults = read_yaml_mapping(shared_root(library_root) / "registry/module-defaults.yaml").get("modules", [])
        rows = [row for row in defaults if isinstance(row, dict) and row.get("module_type") == "audit_spec"] if isinstance(defaults, list) else []
    active_ids: list[str] = []
    for row in rows:
        for document_id in _active_versions(row):
            if document_id not in active_ids:
                active_ids.append(document_id)
    if not active_ids:
        raise AuditPipelineError("AUDIT_SPEC_NOT_FOUND", "audit_spec_selection", "没有 active Audit Specs")

    documents, issues = load_valid_documents(library_root, story_id=story_id, include_shared=True)
    if issues:
        raise AuditPipelineError("AUDIT_SPEC_NOT_FOUND", "audit_spec_selection", "Audit 选择前仓库校验失败",
                                 details={"issues": [f"{item.path}: {item.message}" for item in issues[:30]]})
    audits = [document for document in documents if document.metadata.get("document_type") == "audit_spec"]
    by_id = {document.document_id: document for document in audits}
    indexed_ids = _indexed_audit_ids(index_root, story_id, timeline_id)
    candidates: list[RagDocument] = []
    excluded: list[dict[str, Any]] = []
    for document in audits:
        if document.document_id not in active_ids:
            reason = "未被当前 module-map 选择" if document.metadata.get("status") == "active" else f"status={document.metadata.get('status')}"
            excluded.append(_selection_record(document, reason))
    for document_id in active_ids:
        document = by_id.get(document_id)
        if document is None:
            raise AuditPipelineError("AUDIT_SPEC_NOT_FOUND", "audit_spec_selection", f"module-map 指向不存在 Audit Spec: {document_id}", source_ids=[document_id])
        metadata = document.metadata
        if metadata.get("status") != "active" or metadata.get("module_type") != "audit":
            raise AuditPipelineError("AUDIT_SPEC_NOT_FOUND", "audit_spec_selection", f"Audit Spec 非 active 或类型错误: {document_id}", source_ids=[document_id])
        identity = (str(metadata.get("story_id")), str(metadata.get("timeline_id")))
        if identity not in ((SHARED_STORY_ID, SHARED_TIMELINE_ID), (story_id, timeline_id)):
            raise AuditPipelineError("AUDIT_CROSS_STORY_SOURCE", "audit_spec_selection", f"Audit Spec 越过 story/timeline: {document_id}", source_ids=[document_id])
        if document_id not in indexed_ids:
            raise AuditPipelineError("AUDIT_SPEC_NOT_FOUND", "audit_spec_selection", f"Audit Spec 尚未进入隔离索引: {document_id}", source_ids=[document_id])
        matches, reason = _matches_audit(document, task_type, scene_types)
        if matches:
            candidates.append(document)
        else:
            excluded.append(_selection_record(document, reason))

    selected: list[RagDocument] = []
    conflicts: list[dict[str, Any]] = []
    groups: dict[str, list[RagDocument]] = {}
    for document in candidates:
        groups.setdefault(str(document.metadata.get("audit_id")), []).append(document)
    for audit_id, group in groups.items():
        highest_scope = max(SCOPE_RANK.get(str(document.metadata.get("audit_scope")), -1) for document in group)
        scoped = [document for document in group if SCOPE_RANK.get(str(document.metadata.get("audit_scope")), -1) == highest_scope]
        highest_priority = max(PRIORITY_RANK.get(str(document.metadata.get("priority")), 2) for document in scoped)
        finalists = [document for document in scoped if PRIORITY_RANK.get(str(document.metadata.get("priority")), 2) == highest_priority]
        mandatory = [document for document in finalists if document.metadata.get("enforcement") == "mandatory"]
        if len(mandatory) > 1:
            conflicts.append({"audit_id": audit_id, "document_ids": [document.document_id for document in mandatory], "reason": "同一 selector key 存在 mandatory active 冲突"})
            continue
        chosen = mandatory[0] if mandatory else finalists[0]
        if chosen.metadata.get("dimension") in FACTUAL_DIMENSIONS and chosen.metadata.get("story_id") != SHARED_STORY_ID:
            policy = chosen.body.get("audit", {}) if isinstance(chosen.body, dict) else {}
            if chosen.metadata.get("enforcement") != "mandatory" or policy.get("preserve_mandatory_checks") is not True:
                raise AuditPipelineError("AUDIT_SPEC_CONFLICT", "audit_spec_selection", f"事实层 override 削弱 mandatory checks: {chosen.document_id}", source_ids=[chosen.document_id])
            chosen_checks = {
                str(row.get("check_id")) for row in policy.get("checks", [])
                if isinstance(row, Mapping) and row.get("check_id")
            }
            inherited_checks = {
                str(row.get("check_id"))
                for document in group
                if document is not chosen and document.metadata.get("enforcement") == "mandatory"
                for row in document.body.get("audit", {}).get("checks", [])
                if isinstance(row, Mapping) and row.get("check_id")
            }
            missing_checks = sorted(inherited_checks - chosen_checks)
            if missing_checks:
                raise AuditPipelineError(
                    "AUDIT_SPEC_CONFLICT",
                    "audit_spec_selection",
                    f"事实层 override 未保留 inherited mandatory checks: {chosen.document_id}",
                    source_ids=[chosen.document_id, *missing_checks],
                    details={"missing_checks": missing_checks},
                )
        selected.append(chosen)
        for document in group:
            if document is not chosen:
                excluded.append(_selection_record(document, f"被更具体或更高优先级 {chosen.document_id} 覆盖"))
    if conflicts:
        raise AuditPipelineError("AUDIT_SPEC_CONFLICT", "audit_spec_selection", "Audit Spec mandatory 冲突",
                                 source_ids=[item for row in conflicts for item in row["document_ids"]], details={"conflicts": conflicts})
    selected_ids = {str(document.metadata.get("audit_id")) for document in selected}
    missing = sorted(AUDIT_BASE_IDS - selected_ids)
    if missing:
        raise AuditPipelineError("AUDIT_SPEC_NOT_FOUND", "audit_spec_selection", f"缺少基础 Audit Specs: {missing}", source_ids=missing)
    selected.sort(key=lambda document: (0 if document.metadata.get("dimension") == "master" else AUDIT_DIMENSIONS.index(str(document.metadata.get("dimension"))) + 1, document.document_id))
    identity = {"story_id": story_id, "timeline_id": timeline_id, "task_type": task_type, "scene_types": list(scene_types)}
    system_spec = yaml.safe_dump({"active_audit_specs": [{"metadata": copy.deepcopy(document.metadata), **copy.deepcopy(document.body)} for document in selected]}, allow_unicode=True, sort_keys=False, width=120)
    return AuditModuleSelection(identity, tuple(selected), tuple(_selection_record(document, "module-map active + selector 精确匹配") for document in selected), tuple(excluded), tuple(conflicts), system_spec)


def _audit_spec_payload(document: RagDocument) -> dict[str, Any]:
    keys = ("document_id", "audit_id", "story_id", "timeline_id", "audit_scope", "dimension", "task_type", "scene_type", "priority", "enforcement", "version", "status")
    return {"metadata": {key: copy.deepcopy(document.metadata.get(key)) for key in keys}, "audit": copy.deepcopy(document.body.get("audit", {}))}


def _minimal_context(handoff: GeneratorPlanningHandoff) -> tuple[list[Any], list[Any], dict[str, Any], dict[str, Any]]:
    writing = handoff.writing_context
    canon = copy.deepcopy(writing.get("relevant_canon", writing.get("canon_constraints", [])))
    if not isinstance(canon, list):
        canon = [canon] if canon else []
    history: list[Any] = []
    previous = writing.get("immediate_previous_scene")
    if previous not in (None, "", [], {}):
        history.append(copy.deepcopy(previous))
    characters = copy.deepcopy(writing.get("character_states", {}))
    if not isinstance(characters, dict):
        characters = {"items": characters if isinstance(characters, list) else []}
    world_keys = ("current_location", "current_time", "relevant_relationships", "active_conflicts", "unresolved")
    world = {key: copy.deepcopy(writing.get(key)) for key in world_keys if key in writing}
    return canon, history, characters, world


def build_audit_input(
    handoff: GeneratorPlanningHandoff,
    audit_modules: AuditModuleSelection,
    style_modules: StageModuleSelection,
    generator_input: Mapping[str, Any],
    skeleton_output: Mapping[str, Any],
    rendering_output: Mapping[str, Any],
    generator_validations: Mapping[str, Any],
    *,
    audit_run_id: str | None = None,
    draft_provenance: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    request = handoff.request
    run_id = audit_run_id or f"audit-{uuid.uuid4().hex}"
    canon, history, characters, world = _minimal_context(handoff)
    source_ids = [str(row.get("source_id")) for row in handoff.writing_context.get("source_index", []) if isinstance(row, dict) and row.get("source_id")]
    value = {
        "audit_input": {
            "metadata": {
                "task_id": handoff.task_id,
                "audit_run_id": run_id,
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
            "generator_input": copy.deepcopy(dict(generator_input)),
            "skeleton_draft": copy.deepcopy(dict(skeleton_output)),
            "rendered_draft": copy.deepcopy(dict(rendering_output)),
            "draft_coverage": copy.deepcopy(rendering_output.get("draft_coverage")),
            "generator_validations": copy.deepcopy(dict(generator_validations)),
            "resolved_outline_contract": copy.deepcopy(handoff.resolved_outline_contract),
            "canon_constraints": canon,
            "relevant_history": history,
            "current_character_state": characters,
            "current_world_state": world,
            "active_audit_specs": [_audit_spec_payload(document) for document in audit_modules.documents],
            "active_style_rules": style_modules.summaries(),
            "provenance": {
                "planning_task_id": handoff.task_id,
                "generator_input_sha256": _stable_hash(generator_input),
                "skeleton_sha256": _stable_hash(skeleton_output.get("content", "")),
                "rendered_sha256": _stable_hash(rendering_output.get("content", "")),
                "active_draft": copy.deepcopy(dict(draft_provenance or {
                    "producer": "generator",
                    "artifact_id": None,
                    "artifact_type": "rendered_draft",
                    "sha256": hashlib.sha256(str(rendering_output.get("content", "")).encode("utf-8")).hexdigest(),
                })),
                "audit_module_versions": [{"document_id": document.document_id, "audit_id": document.metadata.get("audit_id"), "version": document.metadata.get("version")} for document in audit_modules.documents],
                "style_module_ids": style_modules.document_ids,
                "source_ids": list(dict.fromkeys(source_ids)),
                "raw_outline_supplied": False,
                "full_history_supplied": False,
                "write_targets": ["runtime/current-task/audit-input.yaml", "runtime/current-task/audit-module-selection.yaml", "runtime/current-task/audit-report.yaml", "runtime/current-task/revision-plan.yaml", "runtime/current-task/audit-stage.yaml"],
            },
        }
    }
    validate_audit_input(value["audit_input"], handoff=handoff, audit_modules=audit_modules, style_modules=style_modules)
    return value


def _walk_mappings(value: Any) -> Sequence[Mapping[str, Any]]:
    rows: list[Mapping[str, Any]] = []
    if isinstance(value, Mapping):
        rows.append(value)
        for child in value.values():
            rows.extend(_walk_mappings(child))
    elif isinstance(value, list):
        for child in value:
            rows.extend(_walk_mappings(child))
    return rows


def validate_audit_input(
    audit_input: Mapping[str, Any],
    *,
    handoff: GeneratorPlanningHandoff | None = None,
    audit_modules: AuditModuleSelection | None = None,
    style_modules: StageModuleSelection | None = None,
) -> dict[str, Any]:
    errors: list[str] = []
    metadata = audit_input.get("metadata")
    if not isinstance(metadata, Mapping):
        raise AuditPipelineError("AUDIT_INPUT_INVALID", "audit_input", "audit_input.metadata 缺失")
    required_identity = ("task_id", "audit_run_id", "story_id", "timeline_id", "volume", "chapter", "task_type")
    for key in required_identity:
        if metadata.get(key) in (None, ""):
            errors.append(f"metadata.{key} 缺失")
    if metadata.get("status") != "runtime":
        errors.append("metadata.status 必须为 runtime")
    if not str(metadata.get("audit_run_id", "")).startswith("audit-"):
        errors.append("metadata.audit_run_id 格式无效")
    required_maps = (
        "execution_contract", "generation_plan", "writing_context", "generator_input",
        "skeleton_draft", "rendered_draft", "generator_validations", "resolved_outline_contract",
        "current_character_state", "current_world_state", "provenance",
    )
    for key in required_maps:
        if not isinstance(audit_input.get(key), Mapping):
            errors.append(f"audit_input.{key} 必须是映射")
    for key in ("canon_constraints", "relevant_history", "active_audit_specs", "active_style_rules"):
        if not isinstance(audit_input.get(key), list):
            errors.append(f"audit_input.{key} 必须是列表")
    coverage = audit_input.get("draft_coverage")
    if not isinstance(coverage, Mapping) or not isinstance(coverage.get("nodes"), list) or not coverage.get("nodes"):
        raise AuditPipelineError("AUDIT_COVERAGE_MISSING", "audit_input", "rendered draft coverage 缺失", task_id=str(metadata.get("task_id") or "") or None)
    rendered = audit_input.get("rendered_draft", {})
    skeleton = audit_input.get("skeleton_draft", {})
    if not isinstance(rendered, Mapping) or not isinstance(rendered.get("content"), str) or not rendered.get("content"):
        errors.append("rendered_draft.content 缺失")
    based_on = rendered.get("draft_metadata", {}).get("based_on_skeleton") if isinstance(rendered, Mapping) and isinstance(rendered.get("draft_metadata"), Mapping) else None
    expected_skeleton = _stable_hash(skeleton.get("content", "")) if isinstance(skeleton, Mapping) else None
    if based_on != expected_skeleton:
        raise AuditPipelineError("AUDIT_DRAFT_NOT_VALIDATED", "audit_input", "rendered draft 未基于当前已验证 skeleton", task_id=str(metadata.get("task_id") or "") or None)
    validations = audit_input.get("generator_validations", {})
    if isinstance(validations, Mapping):
        for key in ("skeleton", "rendering"):
            value = validations.get(key)
            if not isinstance(value, Mapping) or value.get("valid") is not True:
                errors.append(f"generator_validations.{key} 未通过")
        stage = validations.get("stage")
        if not isinstance(stage, Mapping) or stage.get("stop_reason") != "STOP_BEFORE_AUDIT" or stage.get("audit_executed") is not False:
            errors.append("Generator 未成功停在 Audit 前")
    provenance = audit_input.get("provenance", {})
    if isinstance(provenance, Mapping):
        if provenance.get("raw_outline_supplied") is not False or provenance.get("full_history_supplied") is not False:
            errors.append("Audit 不得注入原始 Outline 或整部 History")
        if provenance.get("rendered_sha256") != _stable_hash(rendered.get("content", "")):
            errors.append("rendered draft provenance hash 不一致")
        active_draft = provenance.get("active_draft")
        if not isinstance(active_draft, Mapping):
            errors.append("active draft provenance is missing")
        else:
            expected_types = {"generator": "rendered_draft", "reviser": "revised_draft", "author": "author_edited_draft"}
            producer = str(active_draft.get("producer") or "")
            if producer not in expected_types or active_draft.get("artifact_type") != expected_types.get(producer):
                errors.append("active draft producer/type is invalid")
            if producer != "generator" and active_draft.get("artifact_id") in (None, ""):
                errors.append("active draft artifact_id is missing")
            actual_content_sha = hashlib.sha256(str(rendered.get("content", "")).encode("utf-8")).hexdigest()
            if active_draft.get("sha256") != actual_content_sha:
                errors.append("active draft artifact SHA does not match content")
        targets = provenance.get("write_targets")
        if not isinstance(targets, list) or any(not str(target).startswith("runtime/current-task/") for target in targets):
            raise AuditPipelineError("AUDIT_FORBIDDEN_PERSISTENT_WRITE", "audit_input", "Audit write_targets 只能指向 current-task runtime", task_id=str(metadata.get("task_id") or "") or None)
    else:
        errors.append("provenance 缺失")

    story_id = str(metadata.get("story_id", ""))
    timeline_id = str(metadata.get("timeline_id", ""))
    for row in _walk_mappings({
        "canon": audit_input.get("canon_constraints"),
        "history": audit_input.get("relevant_history"),
        "characters": audit_input.get("current_character_state"),
        "world": audit_input.get("current_world_state"),
    }):
        row_story = row.get("story_id")
        row_timeline = row.get("timeline_id")
        if row_story not in (None, "", story_id, SHARED_STORY_ID):
            raise AuditPipelineError("AUDIT_CROSS_STORY_SOURCE", "audit_input", f"上下文混入其他作品: {row_story}", task_id=str(metadata.get("task_id") or "") or None)
        if row_timeline not in (None, "", timeline_id, SHARED_TIMELINE_ID):
            raise AuditPipelineError("AUDIT_CROSS_STORY_SOURCE", "audit_input", f"上下文混入其他世界线: {row_timeline}", task_id=str(metadata.get("task_id") or "") or None)

    if handoff is not None:
        request = handoff.request
        expected = {key: request.get(key) for key in ("story_id", "timeline_id", "volume", "chapter", "scene", "task_type", "scene_types")}
        expected["task_id"] = handoff.task_id
        if any(metadata.get(key) != value for key, value in expected.items()):
            raise AuditPipelineError("AUDIT_IDENTITY_MISMATCH", "audit_input", "Audit identity 与 Planning/Generator handoff 不一致", task_id=handoff.task_id)
        if audit_input.get("execution_contract") != handoff.execution_contract or audit_input.get("generation_plan") != handoff.generation_plan:
            errors.append("execution_contract/generation_plan 与已验证 Planning handoff 不一致")
        if audit_input.get("resolved_outline_contract") != handoff.resolved_outline_contract:
            errors.append("resolved_outline_contract 不是 Planning 已解析版本")
        try:
            validate_generator_input(audit_input.get("generator_input", {}), handoff=handoff)
        except GeneratorPipelineError as exc:
            errors.append(f"generator_input 无效: {exc.code}")
    if audit_modules is not None:
        selected = [row.get("metadata", {}).get("document_id") for row in audit_input.get("active_audit_specs", []) if isinstance(row, Mapping)]
        if selected != audit_modules.document_ids:
            errors.append("active_audit_specs 与 selector 不一致")
    if style_modules is not None:
        style_ids = [row.get("document_id") for row in audit_input.get("active_style_rules", []) if isinstance(row, Mapping)]
        if style_ids != style_modules.document_ids:
            errors.append("active_style_rules 与 selector 不一致")
    if len(audit_input.get("relevant_history", [])) > 1:
        errors.append("relevant_history 不是最小上一场景上下文")
    forbidden_input_keys = {"raw_outline", "full_history", "all_history", "entire_history", "whole_work", "production_text"}
    actual_keys = {str(key) for row in _walk_mappings(audit_input) for key in row}
    leaked = sorted(actual_keys & forbidden_input_keys)
    if leaked:
        errors.append(f"Audit input 注入整部作品或原始资料: {leaked}")
    if errors:
        raise AuditPipelineError("AUDIT_INPUT_INVALID", "audit_input", "Audit input validation failed", task_id=str(metadata.get("task_id") or "") or None, details={"errors": errors})
    return {
        "status": "passed",
        "task_id": metadata.get("task_id"),
        "audit_run_id": metadata.get("audit_run_id"),
        "generator_validated": True,
        "coverage_present": True,
        "minimal_context": True,
        "production_write_targets": False,
    }


def audit_issue_schema() -> dict[str, Any]:
    """Return the transport schema generated from the Audit validator vocabulary."""

    nonempty_value = {"not": {"enum": [None, "", [], {}]}}
    return {
        "type": "object",
        "required": list(AUDIT_ISSUE_REQUIRED_FIELDS),
        "properties": {
            "issue_id": {"type": "string", "minLength": 1},
            "dimension": {"type": "string", "enum": list(AUDIT_DIMENSIONS)},
            "severity": {"type": "string", "enum": list(AUDIT_SEVERITIES)},
            "check_mode": {"type": "string", "enum": list(AUDIT_CHECK_MODES)},
            **{key: copy.deepcopy(nonempty_value) for key in AUDIT_ISSUE_NONEMPTY_FIELDS},
            "evidence": {
                "type": "object",
                "required": list(AUDIT_EVIDENCE_FIELDS),
                "properties": {key: {"type": "array"} for key in AUDIT_EVIDENCE_FIELDS},
                "additionalProperties": True,
            },
            "source_trace": {"type": "array", "minItems": 1},
            "auto_fix_allowed": {"type": "boolean"},
            "fallback_stage": {"type": "string", "enum": list(AUDIT_FALLBACKS)},
            "blocks_release": {"type": "boolean"},
            "dependencies": {"type": "array"},
            "root_cause_id": {"type": "string"},
        },
        # The existing validator is authoritative and only rejects hidden-reasoning
        # keys, so the transport schema must not silently narrow extension fields.
        "additionalProperties": True,
    }


def audit_issue_contract_payload() -> dict[str, Any]:
    """One serializable authority for Prompt, template, schema and consistency tests."""

    return {
        "contract_version": AUDIT_ISSUE_CONTRACT_VERSION,
        "path": "audit_report.issues[]",
        "required_fields": list(AUDIT_ISSUE_REQUIRED_FIELDS),
        "optional_fields": list(AUDIT_ISSUE_OPTIONAL_FIELDS),
        "enums": {
            "dimension": list(AUDIT_DIMENSIONS),
            "severity": list(AUDIT_SEVERITIES),
            "check_mode": list(AUDIT_CHECK_MODES),
            "fallback_stage": list(AUDIT_FALLBACKS),
        },
        "evidence": {
            "required_fields": list(AUDIT_EVIDENCE_FIELDS),
            "at_least_one_nonempty": True,
            "draft_spans": {"item_shape": {"start": "integer >= 0", "end": "integer > start and <= rendered length"}},
        },
        "field_rules": {
            "issue_id": "nonempty and unique within issues[]",
            "source_trace": "nonempty list",
            "dependencies": "list containing only issue_id values present in the same issues[]",
            "blocks_release": "true exactly for critical or major; false otherwise",
            "auto_fix_allowed": "must be false for critical or major",
            "fallback_stage": "canonical output field; select a legal enum without changing issue semantics",
            "root_cause_id": "optional; repeated root causes require dependency links",
        },
        "input_compatibility_aliases": {
            "fallback": {
                "canonical_field": AUDIT_ISSUE_COMPATIBILITY_ALIASES["fallback"],
                "accepted_only_when": "fallback_stage is absent and fallback is a legal fallback_stage enum",
                "conflict_policy": "fail when fallback and fallback_stage are both present with different values",
                "output_policy": "do not emit fallback; emit fallback_stage",
            }
        },
        "schema": audit_issue_schema(),
    }


def render_audit_issue_prompt_contract() -> str:
    payload = {"authoritative_audit_issue_contract": audit_issue_contract_payload()}
    return "AUTHORITATIVE AUDIT issues[] NESTED CONTRACT (generated from the validator vocabulary):\n" + yaml.safe_dump(
        payload,
        allow_unicode=True,
        sort_keys=False,
        width=140,
    ).rstrip()


def render_audit_issue_template_contract() -> str:
    """Render the generated comment header embedded in the repository YAML template."""

    contract = audit_issue_contract_payload()
    # The template needs the complete field contract, while the machine schema is
    # already exposed by the real executor protocol artifact and would only repeat
    # the same field list in a human-facing comment block.
    contract.pop("schema")
    dumped = yaml.safe_dump(
        {"authoritative_audit_issue_contract": contract},
        allow_unicode=True,
        sort_keys=False,
        width=140,
    ).rstrip()
    lines = [
        "# GENERATED AUDIT issues[] CONTRACT -- source: novel_rag.audit.audit_issue_contract_payload",
        *(f"# {line}" if line else "#" for line in dumped.splitlines()),
        "# END GENERATED AUDIT issues[] CONTRACT",
    ]
    return "\n".join(lines) + "\n"


def audit_report_schema() -> dict[str, Any]:
    """Return the complete outer report schema from the validator vocabulary."""

    nonempty_value = {"not": {"enum": [None, ""]}}
    dimension_row_schema = {
        "type": "object",
        "required": list(AUDIT_DIMENSION_RESULT_REQUIRED_FIELDS),
        "properties": {
            "dimension": {"type": "string", "enum": list(AUDIT_DIMENSIONS)},
            "status": {"type": "string", "enum": list(AUDIT_DIMENSION_STATUSES)},
            "checks_total": {"type": "integer"},
            "checks_passed": {"type": "integer"},
            "issues": {"type": "array"},
        },
        "additionalProperties": True,
    }
    severity_counts = {
        "type": "object",
        "required": list(AUDIT_SEVERITIES),
        "properties": {severity: {"type": "integer"} for severity in AUDIT_SEVERITIES},
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "required": list(AUDIT_REPORT_REQUIRED_FIELDS),
        "properties": {
            "metadata": {
                "type": "object",
                "required": list(AUDIT_REPORT_METADATA_REQUIRED_FIELDS),
                "properties": {
                    "task_id": nonempty_value,
                    "audit_run_id": nonempty_value,
                    "status": {"const": "runtime"},
                    "result": {"type": "string", "enum": list(AUDIT_REPORT_RESULTS)},
                    "highest_severity": {"type": "string", "enum": [*AUDIT_SEVERITIES, "none"]},
                    "created_at": nonempty_value,
                },
                "additionalProperties": True,
            },
            "summary": {
                "type": "object",
                "required": list(AUDIT_SUMMARY_REQUIRED_FIELDS),
                "properties": {
                    "issue_count": {"type": "integer"},
                    "blocking_count": {"type": "integer"},
                    "rerun_required": {"type": "boolean"},
                    "recommended_fallback_stage": {"type": "string", "enum": list(AUDIT_FALLBACKS)},
                    "severity_counts": severity_counts,
                },
                "additionalProperties": True,
            },
            "dimension_results": {
                "type": "array",
                "minItems": len(AUDIT_DIMENSIONS),
                "maxItems": len(AUDIT_DIMENSIONS),
                "prefixItems": [
                    {
                        **copy.deepcopy(dimension_row_schema),
                        "properties": {
                            **copy.deepcopy(dimension_row_schema["properties"]),
                            "dimension": {"const": dimension},
                        },
                    }
                    for dimension in AUDIT_DIMENSIONS
                ],
                "items": False,
            },
            "issues": {"type": "array", "items": audit_issue_schema()},
            "completion": {
                "type": "object",
                "required": list(AUDIT_COMPLETION_REQUIRED_FIELDS),
                "properties": {
                    "mandatory_checks_complete": {"type": "boolean"},
                    "unresolved_critical": {"type": "integer"},
                    "unresolved_major": {"type": "integer"},
                    "release_allowed": {"type": "boolean"},
                },
                "additionalProperties": True,
            },
        },
        "additionalProperties": True,
    }


def audit_outer_contract_payload() -> dict[str, Any]:
    """Single serializable authority for the Audit outer report contract."""

    return {
        "contract_version": AUDIT_REPORT_CONTRACT_VERSION,
        "path": "audit_report",
        "required_fields": list(AUDIT_REPORT_REQUIRED_FIELDS),
        "metadata": {
            "required_fields": list(AUDIT_REPORT_METADATA_REQUIRED_FIELDS),
            "status": "runtime",
            "result_enum": list(AUDIT_REPORT_RESULTS),
            "highest_severity_enum": [*AUDIT_SEVERITIES, "none"],
            "identity_binding": ["task_id", "audit_run_id"],
            "created_at": "nonempty",
        },
        "dimension_results": {
            "required_fields": list(AUDIT_DIMENSION_RESULT_REQUIRED_FIELDS),
            "exact_order": list(AUDIT_DIMENSIONS),
            "status_enum": list(AUDIT_DIMENSION_STATUSES),
            "issues_rule": "exact ordered issue_id list from root issues[] for this dimension",
            "checks_rule": "checks_total and checks_passed are integers and checks_total >= checks_passed",
        },
        "summary": {
            "required_fields": list(AUDIT_SUMMARY_REQUIRED_FIELDS),
            "optional_fields": ["severity_counts"],
            "rules": {
                "issue_count": "len(issues)",
                "blocking_count": "critical count + major count",
                "rerun_required": "recommended fallback is not none or local_revision",
                "recommended_fallback_stage": "earliest legal fallback_stage across issues, else none",
                "severity_counts": "if emitted, exact counts for every severity enum",
            },
        },
        "completion": {
            "required_fields": list(AUDIT_COMPLETION_REQUIRED_FIELDS),
            "rules": {
                "mandatory_checks_complete": "all eight dimension rows have a legal status",
                "unresolved_critical": "critical issue count",
                "unresolved_major": "major issue count",
                "release_allowed": "formal release gate result; critical/major thresholds and mandatory dimensions apply",
            },
        },
        "cross_field_rules": {
            "metadata.result": "fail when release is blocked; pass_with_warnings when release is allowed with issues; otherwise pass",
            "metadata.highest_severity": "highest issue severity, else none",
            "dimension_results[].status": "fail for critical/major issues; pass_with_warnings for only nonblocking issues; otherwise pass",
            "release_decision": "must remain mathematically consistent across issues, summary, metadata and completion",
        },
        "input_compatibility_aliases": {
            **copy.deepcopy(AUDIT_OUTER_FIELD_ALIASES),
            "result_value_aliases": copy.deepcopy(AUDIT_RESULT_VALUE_ALIASES),
            "policy": "promote only recognized aliases when the canonical field is absent; conflicting alias/canonical values fail; never synthesize missing fields",
        },
        "issue_contract": {
            "contract_version": AUDIT_ISSUE_CONTRACT_VERSION,
            "path": "audit_report.issues[]",
            "authority": "audit_issue_contract_payload",
        },
        "schema": audit_report_schema(),
    }


def render_audit_outer_prompt_contract() -> str:
    payload = {"authoritative_audit_outer_contract": audit_outer_contract_payload()}
    return "AUTHORITATIVE AUDIT OUTER audit_report CONTRACT (generated from the validator vocabulary):\n" + yaml.safe_dump(
        payload,
        allow_unicode=True,
        sort_keys=False,
        width=140,
    ).rstrip()


def render_audit_prompt_contract() -> str:
    return render_audit_outer_prompt_contract() + "\n\n" + render_audit_issue_prompt_contract()


def render_audit_outer_template_contract() -> str:
    contract = audit_outer_contract_payload()
    contract.pop("schema")
    dumped = yaml.safe_dump(
        {"authoritative_audit_outer_contract": contract},
        allow_unicode=True,
        sort_keys=False,
        width=140,
    ).rstrip()
    lines = [
        "# GENERATED AUDIT OUTER CONTRACT -- source: novel_rag.audit.audit_outer_contract_payload",
        *(f"# {line}" if line else "#" for line in dumped.splitlines()),
        "# END GENERATED AUDIT OUTER CONTRACT",
    ]
    return "\n".join(lines) + "\n"


def canonicalize_audit_issue_aliases(report: Mapping[str, Any]) -> dict[str, Any]:
    """Canonicalize the sole authorized legacy issue alias without semantic edits."""

    canonical = copy.deepcopy(dict(report))
    issues = canonical.get("issues")
    if not isinstance(issues, list):
        return canonical
    for index, issue in enumerate(issues):
        if not isinstance(issue, dict) or "fallback" not in issue:
            continue
        fallback = issue["fallback"]
        if "fallback_stage" in issue:
            if issue["fallback_stage"] != fallback:
                raise AuditPipelineError(
                    "AUDIT_ISSUE_ALIAS_CONFLICT",
                    "audit_canonicalization",
                    f"issues[{index}] fallback conflicts with fallback_stage",
                    details={
                        "issue_id": issue.get("issue_id"),
                        "fallback": fallback,
                        "fallback_stage": issue["fallback_stage"],
                    },
                )
            continue
        if fallback in AUDIT_FALLBACKS:
            issue["fallback_stage"] = fallback
            del issue["fallback"]
    return canonical


def _outer_alias_conflict(path: str, alias_value: Any, canonical_value: Any) -> AuditPipelineError:
    return AuditPipelineError(
        "AUDIT_OUTER_ALIAS_CONFLICT",
        "audit_canonicalization",
        f"{path} alias conflicts with canonical field",
        details={"path": path, "alias_value": alias_value, "canonical_value": canonical_value},
    )


def canonicalize_audit_outer_aliases(report: Mapping[str, Any]) -> dict[str, Any]:
    """Promote only explicit, semantics-preserving outer aliases; never fill omissions."""

    canonical = copy.deepcopy(dict(report))
    metadata = canonical.get("metadata")
    if isinstance(metadata, dict) and metadata.get("result") in AUDIT_RESULT_VALUE_ALIASES:
        metadata["result"] = AUDIT_RESULT_VALUE_ALIASES[str(metadata["result"])]

    rows = canonical.get("dimension_results")
    if isinstance(rows, list):
        for index, row in enumerate(rows):
            if not isinstance(row, dict):
                continue
            if "result" in row:
                alias_value = row["result"]
                promoted = AUDIT_RESULT_VALUE_ALIASES.get(str(alias_value), alias_value)
                if promoted in AUDIT_DIMENSION_STATUSES:
                    if "status" in row and row["status"] != promoted:
                        raise _outer_alias_conflict(f"dimension_results[{index}].result", alias_value, row["status"])
                    row.setdefault("status", promoted)
                    del row["result"]
            if "issue_ids" in row and isinstance(row["issue_ids"], list):
                alias_value = row["issue_ids"]
                if "issues" in row and row["issues"] != alias_value:
                    raise _outer_alias_conflict(f"dimension_results[{index}].issue_ids", alias_value, row["issues"])
                row.setdefault("issues", copy.deepcopy(alias_value))
                del row["issue_ids"]

    summary = canonical.get("summary")
    if isinstance(summary, dict):
        for alias, target in (("total_issues", "issue_count"), ("blocking_issue_count", "blocking_count")):
            if alias not in summary or isinstance(summary[alias], bool) or not isinstance(summary[alias], int):
                continue
            alias_value = summary[alias]
            if target in summary and summary[target] != alias_value:
                raise _outer_alias_conflict(f"summary.{alias}", alias_value, summary[target])
            summary.setdefault(target, alias_value)
            del summary[alias]
    return canonical


def _audit_output_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "required": ["audit_report"],
        "properties": {
            "audit_report": audit_report_schema()
        },
        "additionalProperties": False,
    }


def _parse_audit_output(value: Mapping[str, object] | str) -> dict[str, Any]:
    if isinstance(value, str):
        try:
            value = yaml.safe_load(value)
        except yaml.YAMLError as exc:
            raise AuditPipelineError("AUDIT_REPORT_INVALID", "audit", "Audit executor 返回不可解析 YAML") from exc
    if not isinstance(value, Mapping) or set(value) != {"audit_report"} or not isinstance(value.get("audit_report"), Mapping):
        raise AuditPipelineError("AUDIT_REPORT_INVALID", "audit", "Audit executor 必须只返回 audit_report 根节点")
    outer = canonicalize_audit_outer_aliases(value["audit_report"])
    return canonicalize_audit_issue_aliases(outer)


def run_audit(
    executor: AuditStageExecutor | None,
    audit_modules: AuditModuleSelection,
    audit_input_wrapper: Mapping[str, Any],
) -> dict[str, Any]:
    audit_input = audit_input_wrapper.get("audit_input")
    if not isinstance(audit_input, Mapping):
        raise AuditPipelineError("AUDIT_INPUT_INVALID", "audit", "audit_input wrapper 无效")
    task_id = str(audit_input.get("metadata", {}).get("task_id", "")) or None
    if executor is None:
        raise AuditPipelineError(
            "AUDIT_EXECUTION_FAILED", "audit",
            "Audit Spec 与结构化审计接线完成\n静态与 fake 验收通过\n真实语义 Audit 阻塞",
            task_id=task_id,
            details={"real_semantic_audit": "blocked", "production_fake_available": False},
        )
    try:
        raw = executor.run("audit", audit_modules.system_spec, copy.deepcopy(dict(audit_input_wrapper)), _audit_output_schema())
    except AuditExecutorFailure as exc:
        raise AuditPipelineError("AUDIT_EXECUTION_FAILED", "audit", str(exc), task_id=task_id, retryable=exc.retryable, details={"executor_kind": exc.kind}) from exc
    except TimeoutError as exc:
        raise AuditPipelineError("AUDIT_EXECUTION_FAILED", "audit", "Audit executor timeout", task_id=task_id, retryable=True) from exc
    except Exception as exc:
        raise AuditPipelineError("AUDIT_EXECUTION_FAILED", "audit", f"Audit executor failed: {exc}", task_id=task_id) from exc
    return _parse_audit_output(raw)


def _issue_counts(issues: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    return {severity: sum(1 for issue in issues if issue.get("severity") == severity) for severity in AUDIT_SEVERITIES}


def _highest_severity(issues: Sequence[Mapping[str, Any]]) -> str:
    values = [str(issue.get("severity")) for issue in issues if issue.get("severity") in SEVERITY_RANK]
    return min(values, key=lambda value: SEVERITY_RANK[value]) if values else "none"


def _recommended_fallback(issues: Sequence[Mapping[str, Any]]) -> str:
    values = [str(issue.get("fallback_stage")) for issue in issues if issue.get("fallback_stage") in FALLBACK_RANK and issue.get("fallback_stage") != "none"]
    return min(values, key=lambda value: FALLBACK_RANK[value]) if values else "none"


def evaluate_release_gate(report: Mapping[str, Any], specs: Sequence[RagDocument] | AuditModuleSelection | None = None) -> dict[str, Any]:
    issues = report.get("issues", [])
    issue_rows = [issue for issue in issues if isinstance(issue, Mapping)] if isinstance(issues, list) else []
    counts = _issue_counts(issue_rows)
    dimension_rows = report.get("dimension_results", [])
    completed = {str(row.get("dimension")) for row in dimension_rows if isinstance(row, Mapping) and row.get("status") in AUDIT_DIMENSION_STATUSES} if isinstance(dimension_rows, list) else set()
    missing = [dimension for dimension in AUDIT_DIMENSIONS if dimension not in completed]
    thresholds = {"critical": 0, "major": 0, "moderate": 8, "minor": 20, "cosmetic": 40}
    documents: Sequence[RagDocument] = specs.documents if isinstance(specs, AuditModuleSelection) else specs or ()
    master = next((document for document in documents if document.metadata.get("audit_id") == "audit-master"), None)
    if master is not None:
        policy = master.body.get("audit", {}).get("threshold_policy", {})
        release_policy = policy.get("release_gate", policy) if isinstance(policy, Mapping) else {}
        if isinstance(release_policy, Mapping):
            for severity in AUDIT_SEVERITIES:
                value = release_policy.get(f"{severity}_allowed")
                if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                    thresholds[severity] = value
    exceeded = {severity: counts[severity] - allowed for severity, allowed in thresholds.items() if counts[severity] > allowed}
    release_allowed = not exceeded and not missing
    return {
        "release_allowed": release_allowed,
        "counts": counts,
        "blocking_count": counts["critical"] + counts["major"],
        "mandatory_dimensions_complete": not missing,
        "missing_mandatory_dimensions": missing,
        "thresholds": thresholds,
        "threshold_exceeded": exceeded,
    }


def validate_audit_report(
    report: Mapping[str, Any],
    audit_input: Mapping[str, Any],
    specs: Sequence[RagDocument] | AuditModuleSelection | None = None,
) -> dict[str, Any]:
    errors: list[str] = []
    metadata = report.get("metadata")
    input_meta = audit_input.get("metadata", {})
    if not isinstance(metadata, Mapping):
        raise AuditPipelineError("AUDIT_REPORT_INVALID", "audit_report", "audit_report.metadata 缺失")
    for key in AUDIT_REPORT_METADATA_REQUIRED_FIELDS[:2]:
        if metadata.get(key) != input_meta.get(key):
            errors.append(f"metadata.{key} 与 audit_input 不一致")
    if metadata.get("status") != "runtime":
        errors.append("metadata.status 必须为 runtime")
    if metadata.get("result") not in AUDIT_REPORT_RESULTS:
        errors.append("metadata.result 无效")
    if metadata.get("highest_severity") not in {*AUDIT_SEVERITIES, "none"}:
        errors.append("metadata.highest_severity 无效")
    if not metadata.get("created_at"):
        errors.append("metadata.created_at 缺失")

    dimension_results = report.get("dimension_results")
    if not isinstance(dimension_results, list):
        dimension_results = []
        errors.append("dimension_results 必须是列表")
    dimensions = [row.get("dimension") for row in dimension_results if isinstance(row, Mapping)]
    if dimensions != list(AUDIT_DIMENSIONS):
        raise AuditPipelineError("AUDIT_MANDATORY_DIMENSION_MISSING", "audit_report", "mandatory dimensions 缺失或顺序错误", task_id=str(input_meta.get("task_id") or "") or None, details={"expected": list(AUDIT_DIMENSIONS), "actual": dimensions})

    issues = report.get("issues")
    if not isinstance(issues, list):
        issues = []
        errors.append("issues 必须是列表")
    issue_ids: set[str] = set()
    rendered = audit_input.get("rendered_draft", {})
    content = rendered.get("content", "") if isinstance(rendered, Mapping) else ""
    root_causes: dict[str, list[Mapping[str, Any]]] = {}
    for index, issue in enumerate(issues):
        if not isinstance(issue, Mapping):
            errors.append(f"issues[{index}] 必须是映射")
            continue
        issue_id = str(issue.get("issue_id", ""))
        if not issue_id or issue_id in issue_ids:
            errors.append(f"issues[{index}] issue_id 缺失或重复")
        issue_ids.add(issue_id)
        if issue.get("dimension") not in AUDIT_DIMENSIONS:
            errors.append(f"{issue_id}: dimension 无效")
        if issue.get("severity") not in AUDIT_SEVERITIES:
            errors.append(f"{issue_id}: severity 无效")
        if issue.get("check_mode") not in AUDIT_CHECK_MODES:
            errors.append(f"{issue_id}: check_mode 无效")
        for key in AUDIT_ISSUE_NONEMPTY_FIELDS:
            if issue.get(key) in (None, "", [], {}):
                errors.append(f"{issue_id}: {key} 缺失")
        evidence = issue.get("evidence")
        if not isinstance(evidence, Mapping):
            raise AuditPipelineError("AUDIT_EVIDENCE_MISSING", "audit_report", f"{issue_id}: evidence 缺失", task_id=str(input_meta.get("task_id") or "") or None)
        locators = AUDIT_EVIDENCE_FIELDS
        for locator in locators:
            if not isinstance(evidence.get(locator), list):
                errors.append(f"{issue_id}: evidence.{locator} 必须是列表")
        if not any(isinstance(evidence.get(key), list) and evidence.get(key) for key in locators):
            raise AuditPipelineError("AUDIT_EVIDENCE_MISSING", "audit_report", f"{issue_id}: 无可定位证据", task_id=str(input_meta.get("task_id") or "") or None)
        spans = evidence.get("draft_spans", [])
        if isinstance(spans, list):
            for span in spans:
                if not isinstance(span, Mapping) or isinstance(span.get("start"), bool) or isinstance(span.get("end"), bool) or not isinstance(span.get("start"), int) or not isinstance(span.get("end"), int) or span["start"] < 0 or span["end"] <= span["start"] or span["end"] > len(content):
                    errors.append(f"{issue_id}: draft span 越界或无效")
        trace = issue.get("source_trace")
        if not isinstance(trace, list) or not trace:
            raise AuditPipelineError("AUDIT_EVIDENCE_MISSING", "audit_report", f"{issue_id}: source_trace 缺失", task_id=str(input_meta.get("task_id") or "") or None)
        if issue.get("fallback_stage") not in AUDIT_FALLBACKS:
            raise AuditPipelineError("AUDIT_INVALID_FALLBACK_STAGE", "audit_report", f"{issue_id}: fallback_stage 无效", task_id=str(input_meta.get("task_id") or "") or None)
        expected_block = issue.get("severity") in {"critical", "major"}
        if issue.get("blocks_release") is not expected_block:
            errors.append(f"{issue_id}: blocks_release 与 severity 不一致")
        if issue.get("severity") in {"critical", "major"} and issue.get("auto_fix_allowed") is not False:
            errors.append(f"{issue_id}: critical/major 不得自动修复")
        if issue.get("severity") == "critical" and issue.get("fallback_stage") in {"local_revision", "none"}:
            raise AuditPipelineError("AUDIT_INVALID_FALLBACK_STAGE", "audit_report", f"{issue_id}: critical 不得局部润色或忽略", task_id=str(input_meta.get("task_id") or "") or None)
        if issue.get("dimension") in FACTUAL_DIMENSIONS and issue.get("severity") in {"critical", "major"} and issue.get("fallback_stage") in {"generator_rendering", "local_revision", "none"}:
            raise AuditPipelineError("AUDIT_PREMATURE_STYLE_FIX", "audit_report", f"{issue_id}: 事实层 blocking issue 必须回退事实或结构阶段", task_id=str(input_meta.get("task_id") or "") or None)
        if issue.get("severity") == "cosmetic" and issue.get("fallback_stage") in {"ruler", "judgment", "generator_skeleton", "generator_rendering"}:
            raise AuditPipelineError("AUDIT_PREMATURE_STYLE_FIX", "audit_report", f"{issue_id}: cosmetic 不得触发上游重跑", task_id=str(input_meta.get("task_id") or "") or None)
        dependencies = issue.get("dependencies")
        if not isinstance(dependencies, list):
            errors.append(f"{issue_id}: dependencies 必须是列表")
        root_cause = str(issue.get("root_cause_id", ""))
        if root_cause:
            root_causes.setdefault(root_cause, []).append(issue)
        hidden_keys = {"reasoning", "chain_of_thought", "hidden_reasoning", "analysis_trace"}
        if any(key in row for row in _walk_mappings(issue) for key in hidden_keys):
            errors.append(f"{issue_id}: 报告不得记录隐藏链式推理")
    for issue in issues:
        if isinstance(issue, Mapping):
            for dependency in issue.get("dependencies", []):
                if dependency not in issue_ids:
                    errors.append(f"{issue.get('issue_id')}: dependency 不存在: {dependency}")
    for root_cause, rows in root_causes.items():
        if len(rows) > 1 and not any(row.get("dependencies") for row in rows):
            errors.append(f"root_cause_id={root_cause} 的重复问题没有依赖链接")

    issue_by_dimension = {dimension: [] for dimension in AUDIT_DIMENSIONS}
    for issue in issues:
        if isinstance(issue, Mapping) and issue.get("dimension") in issue_by_dimension:
            issue_by_dimension[str(issue.get("dimension"))].append(str(issue.get("issue_id")))
    for row in dimension_results:
        if not isinstance(row, Mapping):
            errors.append("dimension_results 行必须是映射")
            continue
        dimension = str(row.get("dimension"))
        expected_issues = issue_by_dimension.get(dimension, [])
        if row.get("issues") != expected_issues:
            errors.append(f"dimension_results.{dimension}.issues 与根 issues 不一致")
        if not isinstance(row.get("checks_total"), int) or not isinstance(row.get("checks_passed"), int) or row.get("checks_total", 0) < row.get("checks_passed", 0):
            errors.append(f"dimension_results.{dimension} check counts 无效")
        expected_status = "fail" if any(next((item for item in issues if isinstance(item, Mapping) and item.get("issue_id") == issue_id), {}).get("severity") in {"critical", "major"} for issue_id in expected_issues) else "pass_with_warnings" if expected_issues else "pass"
        if row.get("status") != expected_status:
            errors.append(f"dimension_results.{dimension}.status 不一致")

    gate = evaluate_release_gate(report, specs)
    counts = gate["counts"]
    highest = _highest_severity([issue for issue in issues if isinstance(issue, Mapping)])
    fallback = _recommended_fallback([issue for issue in issues if isinstance(issue, Mapping)])
    summary = report.get("summary")
    if not isinstance(summary, Mapping):
        errors.append("summary 缺失")
    else:
        expected_summary = {
            "issue_count": len(issues),
            "blocking_count": gate["blocking_count"],
            "rerun_required": fallback not in {"none", "local_revision"},
            "recommended_fallback_stage": fallback,
        }
        if any(summary.get(key) != value for key, value in expected_summary.items()):
            errors.append("summary 与 issues/release gate 不一致")
        if isinstance(summary.get("severity_counts"), Mapping) and dict(summary["severity_counts"]) != counts:
            errors.append("summary.severity_counts 不一致")
    expected_result = "fail" if not gate["release_allowed"] else "pass_with_warnings" if issues else "pass"
    if metadata.get("highest_severity") != highest or metadata.get("result") != expected_result:
        errors.append("metadata result/highest_severity 与 issues 不一致")
    completion = report.get("completion")
    if not isinstance(completion, Mapping):
        errors.append("completion 缺失")
    else:
        expected_completion = {
            "mandatory_checks_complete": gate["mandatory_dimensions_complete"],
            "unresolved_critical": counts["critical"],
            "unresolved_major": counts["major"],
            "release_allowed": gate["release_allowed"],
        }
        if any(completion.get(key) != value for key, value in expected_completion.items()):
            errors.append("completion 与 release gate 不一致")
    if errors:
        raise AuditPipelineError("AUDIT_REPORT_INVALID", "audit_report", "Audit report validation failed", task_id=str(input_meta.get("task_id") or "") or None, details={"errors": errors})
    return {"status": "passed", **gate, "result": expected_result, "highest_severity": highest}


def _revision_action(issue: Mapping[str, Any], order: int) -> dict[str, Any]:
    dimension = str(issue["dimension"])
    severity = str(issue["severity"])
    fallback = str(issue["fallback_stage"])
    local_auto = severity in {"minor", "cosmetic"} and fallback in {"local_revision", "none"}
    return {
        "action_id": f"revision-{order:03d}",
        "order": order,
        "issue_ids": [str(issue["issue_id"])],
        "category": dimension,
        "target": copy.deepcopy(issue["affected_scope"]),
        "operation": copy.deepcopy(issue["fix_scope"]),
        "constraints": [f"只处理 {issue['code']} 的已定位根因", f"严重级别保持为 {severity}，未经复审不得降级"],
        "preserve": ["execution_contract", "generation_plan", "已经通过的上游事实与结构"],
        "prohibited_changes": ["不得覆盖正式正文", "不得修改 Canon/History/Outline/State", "不得绕过 Reviser validator"],
        "validation_after": [f"重新执行 {dimension} 审计", "重新计算 release gate"],
        "fallback_stage": fallback,
        "auto_executable": local_auto,
        "requires_user_confirmation": not local_auto,
        "dependencies": copy.deepcopy(issue.get("dependencies", [])),
    }


def build_revision_plan(report: Mapping[str, Any], audit_input: Mapping[str, Any]) -> dict[str, Any]:
    validate_audit_report(report, audit_input)
    issues = [copy.deepcopy(issue) for issue in report.get("issues", []) if isinstance(issue, Mapping)]
    issues.sort(key=lambda issue: (AUDIT_DIMENSIONS.index(str(issue["dimension"])), SEVERITY_RANK[str(issue["severity"])], str(issue["issue_id"])))
    fallback = _recommended_fallback(issues)
    metadata = report["metadata"]
    actions = [_revision_action(issue, index) for index, issue in enumerate(issues, 1)]
    action_for_issue = {action["issue_ids"][0]: action["action_id"] for action in actions}
    for action, issue in zip(actions, issues):
        action["dependencies"] = [
            action_for_issue[dependency]
            for dependency in issue.get("dependencies", [])
            if dependency in action_for_issue
        ]
    plan = {
        "revision_plan": {
            "metadata": {
                "task_id": metadata.get("task_id"),
                "audit_run_id": metadata.get("audit_run_id"),
                "status": "runtime",
                "based_on_report": f"audit-report-{_stable_hash(report)[:16]}",
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
            "strategy": {
                "maximum_rounds": 3,
                "current_round": 1,
                "fallback_stage": fallback,
                "rerun_ruler": fallback == "ruler",
                "rerun_judgment": fallback in {"ruler", "judgment"},
                "rerun_skeleton": fallback in {"ruler", "judgment", "generator_skeleton"},
                "rerun_rendering": fallback in {"ruler", "judgment", "generator_skeleton", "generator_rendering"},
            },
            "ordered_actions": actions,
            "completion_checks": [
                "所有 issue_id 均完成对应验证",
                "八个 mandatory dimensions 重新执行",
                "critical 与 major 均为零后才允许 release",
                "STOP_BEFORE_REVISION 解除前不写回正式资料",
            ],
        }
    }
    validate_revision_plan(plan["revision_plan"], report, audit_input)
    return plan


def validate_revision_plan(plan: Mapping[str, Any], report: Mapping[str, Any], audit_input: Mapping[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    metadata = plan.get("metadata")
    report_meta = report.get("metadata", {})
    if not isinstance(metadata, Mapping):
        raise AuditPipelineError("AUDIT_REVISION_PLAN_INVALID", "revision_plan", "revision_plan.metadata 缺失")
    for key in ("task_id", "audit_run_id"):
        if metadata.get(key) != report_meta.get(key) or metadata.get(key) != audit_input.get("metadata", {}).get(key):
            errors.append(f"metadata.{key} 与 report/input 不一致")
    if metadata.get("status") != "runtime" or not metadata.get("based_on_report") or not metadata.get("created_at"):
        errors.append("revision plan metadata 不完整")
    strategy = plan.get("strategy")
    if not isinstance(strategy, Mapping):
        errors.append("strategy 缺失")
        strategy = {}
    if strategy.get("maximum_rounds") != 3 or strategy.get("current_round") != 1:
        errors.append("revision rounds 必须为 maximum=3/current=1")
    if strategy.get("fallback_stage") not in AUDIT_FALLBACKS:
        raise AuditPipelineError("AUDIT_INVALID_FALLBACK_STAGE", "revision_plan", "strategy.fallback_stage 无效")
    issues = {str(issue.get("issue_id")): issue for issue in report.get("issues", []) if isinstance(issue, Mapping)}
    actions = plan.get("ordered_actions")
    if not isinstance(actions, list):
        actions = []
        errors.append("ordered_actions 必须是列表")
    action_for_issue = {
        str(issue_id): str(action.get("action_id"))
        for action in actions if isinstance(action, Mapping)
        for issue_id in (action.get("issue_ids") if isinstance(action.get("issue_ids"), list) else [])
    }
    covered: list[str] = []
    previous_key: tuple[int, int] | None = None
    action_ids: set[str] = set()
    for index, action in enumerate(actions, 1):
        if not isinstance(action, Mapping):
            errors.append(f"ordered_actions[{index}] 必须是映射")
            continue
        action_id = str(action.get("action_id", ""))
        if not action_id or action_id in action_ids or action.get("order") != index:
            errors.append(f"action {index} id/order 无效")
        action_ids.add(action_id)
        issue_ids = action.get("issue_ids")
        if not isinstance(issue_ids, list) or not issue_ids or any(issue_id not in issues for issue_id in issue_ids):
            errors.append(f"{action_id}: issue_ids 无效")
            continue
        covered.extend(str(issue_id) for issue_id in issue_ids)
        root_issue = issues[str(issue_ids[0])]
        key = (AUDIT_DIMENSIONS.index(str(root_issue["dimension"])), SEVERITY_RANK[str(root_issue["severity"])])
        if previous_key is not None and key < previous_key:
            errors.append("ordered_actions 未按事实结构到文风句词排序")
        previous_key = key
        if not isinstance(action.get("preserve"), list) or not action.get("preserve"):
            errors.append(f"{action_id}: preserve 缺失")
        if not isinstance(action.get("prohibited_changes"), list) or not action.get("prohibited_changes"):
            errors.append(f"{action_id}: prohibited_changes 缺失")
        if not isinstance(action.get("constraints"), list) or not action.get("constraints"):
            errors.append(f"{action_id}: constraints 缺失")
        if action.get("fallback_stage") != root_issue.get("fallback_stage"):
            errors.append(f"{action_id}: fallback 与 issue 不一致")
        local_auto = root_issue.get("severity") in {"minor", "cosmetic"} and root_issue.get("fallback_stage") in {"local_revision", "none"}
        if action.get("auto_executable") is not local_auto:
            errors.append(f"{action_id}: auto_executable 越权")
        if root_issue.get("severity") in {"critical", "major"} and action.get("auto_executable") is not False:
            errors.append(f"{action_id}: critical/major 不得自动执行")
        if root_issue.get("severity") == "cosmetic" and action.get("fallback_stage") in {
            "ruler", "judgment", "generator_skeleton", "generator_rendering",
        }:
            raise AuditPipelineError("AUDIT_PREMATURE_STYLE_FIX", "revision_plan", "cosmetic 不得触发上游重跑")
        if not isinstance(action.get("dependencies"), list):
            errors.append(f"{action_id}: dependencies 必须是列表")
        else:
            for dependency in action.get("dependencies", []):
                if dependency not in action_ids:
                    errors.append(f"{action_id}: dependency 必须指向已经排序在前的 action")
            expected_dependencies = [action_for_issue[value] for value in root_issue.get("dependencies", []) if value in action_for_issue]
            if action.get("dependencies") != expected_dependencies:
                errors.append(f"{action_id}: dependencies 与 issue 根因依赖不一致")
    if sorted(covered) != sorted(issues) or len(covered) != len(set(covered)):
        errors.append("ordered_actions 必须且只能覆盖全部 report issues")
    expected_fallback = _recommended_fallback(list(issues.values()))
    expected_flags = {
        "fallback_stage": expected_fallback,
        "rerun_ruler": expected_fallback == "ruler",
        "rerun_judgment": expected_fallback in {"ruler", "judgment"},
        "rerun_skeleton": expected_fallback in {"ruler", "judgment", "generator_skeleton"},
        "rerun_rendering": expected_fallback in {"ruler", "judgment", "generator_skeleton", "generator_rendering"},
    }
    if any(strategy.get(key) != value for key, value in expected_flags.items()):
        errors.append("strategy fallback/rerun flags 与 issues 不一致")
    checks = plan.get("completion_checks")
    if not isinstance(checks, list) or not checks:
        errors.append("completion_checks 不能为空")
    if errors:
        raise AuditPipelineError("AUDIT_REVISION_PLAN_INVALID", "revision_plan", "Revision plan validation failed", task_id=str(report_meta.get("task_id") or "") or None, details={"errors": errors})
    return {"status": "passed", "actions": len(actions), "fallback_stage": expected_fallback, "plan_only": True}


def _runtime_metadata(artifact_type: str, request: Mapping[str, Any], audit_run_id: str) -> dict[str, Any]:
    return {
        "status": "runtime",
        "document_type": "runtime_artifact",
        "artifact_type": artifact_type,
        "task_id": request.get("request_id"),
        "audit_run_id": audit_run_id,
        "story_id": request.get("story_id"),
        "timeline_id": request.get("timeline_id"),
        "volume": request.get("volume"),
        "chapter": request.get("chapter"),
        "scene": request.get("scene"),
    }


def _write_yaml(path: Path, value: Mapping[str, Any]) -> None:
    path.write_text(yaml.safe_dump(dict(value), allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")


def _executor_provenance(executor: AuditStageExecutor | None) -> dict[str, Any]:
    is_test = bool(getattr(executor, "is_test_backend", False))
    return {
        "backend": str(getattr(executor, "backend_name", type(executor).__name__ if executor is not None else "unconfigured")),
        "deterministic_test_backend": is_test,
        "real_semantic_execution": executor is not None and not is_test,
        "static_checks_distinct": True,
    }


def _atomic_write_audit_runtime(
    library_root: Path,
    *,
    request: Mapping[str, Any],
    audit_input_wrapper: Mapping[str, Any],
    audit_modules: AuditModuleSelection,
    report: Mapping[str, Any],
    revision_plan_wrapper: Mapping[str, Any],
    executor: AuditStageExecutor | None,
) -> Path:
    story_id = str(request.get("story_id", ""))
    audit_run_id = str(audit_input_wrapper["audit_input"]["metadata"]["audit_run_id"])
    runtime_root = _ensure_child(story_runtime_root(library_root, story_id), story_root(library_root, story_id), "runtime")
    target = _ensure_child(planning_current_task_root(library_root, story_id), runtime_root, "current-task", must_exist=True)
    rendered_path = _ensure_child(target / "rendered-draft.md", target, "rendered draft", must_exist=True)
    rendered_before = rendered_path.read_bytes()
    token = uuid.uuid4().hex
    staging = _ensure_child(runtime_root / f".audit-{token}", runtime_root, "audit staging")
    backup = _ensure_child(runtime_root / f".audit-backup-{token}", runtime_root, "audit backup")
    try:
        shutil.copytree(target, staging)
        for filename in AUDIT_RUNTIME_FILES:
            candidate = staging / filename
            if candidate.exists():
                candidate.unlink()
        _write_yaml(staging / "audit-input.yaml", {"metadata": _runtime_metadata("audit_input", request, audit_run_id), **copy.deepcopy(dict(audit_input_wrapper))})
        _write_yaml(staging / "audit-module-selection.yaml", {"metadata": _runtime_metadata("audit_module_selection", request, audit_run_id), **audit_modules.as_dict()})
        _write_yaml(staging / "audit-report.yaml", {"metadata": _runtime_metadata("audit_report", request, audit_run_id), "audit_report": copy.deepcopy(dict(report))})
        _write_yaml(staging / "revision-plan.yaml", {"metadata": _runtime_metadata("revision_plan", request, audit_run_id), **copy.deepcopy(dict(revision_plan_wrapper))})
        release_allowed = bool(report.get("completion", {}).get("release_allowed"))
        _write_yaml(staging / "audit-stage.yaml", {
            "metadata": _runtime_metadata("audit_stage", request, audit_run_id),
            "audit_stage": {
                "task_id": request.get("request_id"),
                "audit_run_id": audit_run_id,
                "status": "passed" if release_allowed else "release_blocked",
                "next_stage": "revision",
                "revision_executed": False,
                "release_allowed": release_allowed,
                "stop_reason": "STOP_BEFORE_REVISION",
                "executor": _executor_provenance(executor),
            },
        })
        for filename in AUDIT_RUNTIME_FILES:
            value = yaml.safe_load((staging / filename).read_text(encoding="utf-8"))
            if not isinstance(value, dict):
                raise AuditPipelineError("AUDIT_FORBIDDEN_PERSISTENT_WRITE", "runtime", f"Invalid staged YAML: {filename}")
        if (staging / "rendered-draft.md").read_bytes() != rendered_before:
            raise AuditPipelineError("AUDIT_FORBIDDEN_PERSISTENT_WRITE", "runtime", "Audit 覆盖了 rendered draft")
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


def _select_audit_context(
    library_root: Path,
    index_root: Path,
    handoff: GeneratorPlanningHandoff,
) -> tuple[AuditModuleSelection, StageModuleSelection]:
    from .planning import select_active_modules

    request = handoff.request
    audit_modules = select_audit_specs(
        library_root,
        index_root,
        story_id=str(request["story_id"]),
        timeline_id=str(request["timeline_id"]),
        task_type=str(request.get("task_type") or "chapter_generation"),
        scene_types=[str(value) for value in request.get("scene_types", [])],
    )
    style_modules = select_active_modules(
        library_root,
        story_id=str(request["story_id"]),
        timeline_id=str(request["timeline_id"]),
        module_type="style_audit",
    )
    if not style_modules.documents:
        raise AuditPipelineError("AUDIT_SPEC_NOT_FOUND", "audit_spec_selection", "Audit 文风与句词层缺少 active Style Audit", task_id=handoff.task_id)
    return audit_modules, style_modules


def _load_audit_context(
    library_root: Path,
    index_root: Path,
    *,
    story_id: str,
    audit_run_id: str | None = None,
) -> tuple[
    GeneratorPlanningHandoff,
    AuditModuleSelection,
    StageModuleSelection,
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
]:
    try:
        handoff, _, generator_styles, generator_input, skeleton, skeleton_validation = _load_generator_runtime_context(
            library_root, index_root, story_id=story_id
        )
        rendering = _load_stage_output(handoff.root, handoff.request, stage="rendering")
        rendering_runtime = validate_generator_rendering_runtime(library_root, index_root, story_id=story_id)
        rendering_validation = rendering_runtime["rendering_validation"]
        stage = rendering_runtime["generator_stage"]
        verified = validate_rendering(generator_input, skeleton, skeleton_validation, rendering)
        if verified != rendering_validation:
            raise AuditPipelineError("AUDIT_DRAFT_NOT_VALIDATED", "audit_input", "rendered draft validation stale", task_id=handoff.task_id)
    except GeneratorPipelineError as exc:
        code = "AUDIT_DRAFT_NOT_VALIDATED" if "RENDER" in exc.code or "SKELETON" in exc.code else "AUDIT_INPUT_INVALID"
        raise AuditPipelineError(code, "generator_handoff", str(exc), task_id=exc.task_id, retryable=exc.retryable, source_ids=exc.source_ids, details={"generator_code": exc.code, **exc.details}) from exc
    audit_modules, style_modules = _select_audit_context(library_root, index_root, handoff)
    if generator_styles.document_ids != style_modules.document_ids:
        raise AuditPipelineError("AUDIT_INPUT_INVALID", "audit_input", "Generator 与 Audit 使用的 Style Audit 版本不一致", task_id=handoff.task_id)
    validations = {
        "skeleton": copy.deepcopy(skeleton_validation),
        "rendering": copy.deepcopy(rendering_validation),
        "stage": copy.deepcopy(stage),
    }
    wrapper = build_audit_input(
        handoff,
        audit_modules,
        style_modules,
        generator_input,
        skeleton,
        rendering,
        validations,
        audit_run_id=audit_run_id,
    )
    return handoff, audit_modules, style_modules, generator_input, skeleton, rendering, validations, wrapper


def inspect_audit(library_root: Path, index_root: Path, *, story_id: str) -> dict[str, Any]:
    handoff, modules, styles, _, _, _, _, wrapper = _load_audit_context(
        library_root, index_root, story_id=story_id, audit_run_id="audit-inspection-preview"
    )
    validation = validate_audit_input(wrapper["audit_input"], handoff=handoff, audit_modules=modules, style_modules=styles)
    runtime_root = planning_current_task_root(library_root, story_id)
    return {
        "audit_inspection": {
            "task_identity": copy.deepcopy(handoff.request),
            "selected_audit_specs": modules.document_ids,
            "selected_style_audits": styles.document_ids,
            "audit_input_validation": validation,
            "dimensions": list(AUDIT_DIMENSIONS),
            "runtime_targets": [str(runtime_root / filename) for filename in AUDIT_RUNTIME_FILES],
            "executor": {
                "configured": False,
                "production_fake_available": False,
                "supported_stages": ["audit"],
                "real_semantic_audit": "blocked",
            },
            "model_called": False,
            "runtime_written": False,
            "revision_executed": False,
        }
    }


def run_audit_pipeline(
    library_root: Path,
    index_root: Path,
    *,
    story_id: str,
    executor: AuditStageExecutor | None,
    write_runtime: bool = False,
) -> dict[str, Any]:
    handoff, modules, styles, _, _, _, _, wrapper = _load_audit_context(library_root, index_root, story_id=story_id)
    audit_input = wrapper["audit_input"]
    input_validation = validate_audit_input(audit_input, handoff=handoff, audit_modules=modules, style_modules=styles)
    before = snapshot_persistent_state(library_root, index_root, story_id)
    report = run_audit(executor, modules, wrapper)
    report_validation = validate_audit_report(report, audit_input, modules)
    revision_plan = build_revision_plan(report, audit_input)
    plan_validation = validate_revision_plan(revision_plan["revision_plan"], report, audit_input)
    after_execution = snapshot_persistent_state(library_root, index_root, story_id)
    if before.digest != after_execution.digest:
        raise AuditPipelineError("AUDIT_FORBIDDEN_PERSISTENT_WRITE", "audit_persistence_guard", "Audit executor 修改了正式资料或索引", task_id=handoff.task_id, details={"before": before.digest, "after": after_execution.digest})
    release_allowed = bool(report_validation["release_allowed"])
    stage = {
        "task_id": handoff.task_id,
        "audit_run_id": audit_input["metadata"]["audit_run_id"],
        "status": "passed" if release_allowed else "release_blocked",
        "next_stage": "revision",
        "revision_executed": False,
        "release_allowed": release_allowed,
        "stop_reason": "STOP_BEFORE_REVISION",
        "executor": _executor_provenance(executor),
    }
    result = {
        "audit_result": {
            "task_identity": copy.deepcopy(handoff.request),
            "audit_module_selection": modules.as_dict()["audit_module_selection"],
            "audit_input": copy.deepcopy(audit_input),
            "input_validation": input_validation,
            "audit_report": copy.deepcopy(report),
            "report_validation": report_validation,
            "revision_plan": copy.deepcopy(revision_plan["revision_plan"]),
            "revision_plan_validation": plan_validation,
            "audit_stage": stage,
        }
    }
    if write_runtime:
        runtime_path = _atomic_write_audit_runtime(
            library_root,
            request=handoff.request,
            audit_input_wrapper=wrapper,
            audit_modules=modules,
            report=report,
            revision_plan_wrapper=revision_plan,
            executor=executor,
        )
        result["audit_result"]["runtime_path"] = str(runtime_path)
    after_runtime = snapshot_persistent_state(library_root, index_root, story_id)
    if before.digest != after_runtime.digest:
        raise AuditPipelineError("AUDIT_FORBIDDEN_PERSISTENT_WRITE", "audit_runtime_guard", "Audit runtime 写入越过 runtime/current-task", task_id=handoff.task_id, details={"before": before.digest, "after": after_runtime.digest})
    return result


def _load_audit_runtime_payload(root: Path, filename: str, key: str, request: Mapping[str, Any]) -> dict[str, Any]:
    path = _ensure_child(root / filename, root, filename, must_exist=True)
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise AuditPipelineError("AUDIT_INPUT_INVALID", "runtime_validation", f"无法读取 {filename}") from exc
    if not isinstance(value, Mapping) or not isinstance(value.get("metadata"), Mapping) or not isinstance(value.get(key), Mapping):
        raise AuditPipelineError("AUDIT_INPUT_INVALID", "runtime_validation", f"{filename} envelope/payload 无效")
    metadata = value["metadata"]
    for identity_key in ("task_id", "story_id", "timeline_id", "volume", "chapter", "scene"):
        expected = request.get("request_id") if identity_key == "task_id" else request.get(identity_key)
        if metadata.get(identity_key) != expected:
            raise AuditPipelineError("AUDIT_IDENTITY_MISMATCH", "runtime_validation", f"{filename} identity mismatch", task_id=str(request.get("request_id") or "") or None)
    payload = copy.deepcopy(dict(value[key]))
    payload_meta = payload.get("metadata")
    if isinstance(payload_meta, Mapping) and metadata.get("audit_run_id") != payload_meta.get("audit_run_id"):
        raise AuditPipelineError("AUDIT_IDENTITY_MISMATCH", "runtime_validation", f"{filename} audit_run_id envelope mismatch", task_id=str(request.get("request_id") or "") or None)
    return payload


def validate_audit_input_runtime(library_root: Path, index_root: Path, *, story_id: str) -> dict[str, Any]:
    handoff, modules, styles, _, _, _, _, expected = _load_audit_context(library_root, index_root, story_id=story_id, audit_run_id="audit-runtime-validation-preview")
    stored = _load_audit_runtime_payload(handoff.root, "audit-input.yaml", "audit_input", handoff.request)
    # The unique run id is intentionally not compared with the preview input.
    return {"audit_input_validation": validate_audit_input(stored, handoff=handoff, audit_modules=modules, style_modules=styles)}


def validate_audit_report_runtime(library_root: Path, index_root: Path, *, story_id: str) -> dict[str, Any]:
    handoff = _load_generator_runtime_context(library_root, index_root, story_id=story_id)[0]
    audit_input = _load_audit_runtime_payload(handoff.root, "audit-input.yaml", "audit_input", handoff.request)
    report = _load_audit_runtime_payload(handoff.root, "audit-report.yaml", "audit_report", handoff.request)
    return {"audit_report_validation": validate_audit_report(report, audit_input)}


def build_revision_plan_runtime(library_root: Path, index_root: Path, *, story_id: str) -> dict[str, Any]:
    handoff = _load_generator_runtime_context(library_root, index_root, story_id=story_id)[0]
    audit_input = _load_audit_runtime_payload(handoff.root, "audit-input.yaml", "audit_input", handoff.request)
    report = _load_audit_runtime_payload(handoff.root, "audit-report.yaml", "audit_report", handoff.request)
    return build_revision_plan(report, audit_input)


def validate_audit_runtime(library_root: Path, index_root: Path, *, story_id: str) -> dict[str, Any]:
    handoff = _load_generator_runtime_context(library_root, index_root, story_id=story_id)[0]
    modules, styles = _select_audit_context(library_root, index_root, handoff)
    root = handoff.root
    audit_input = _load_audit_runtime_payload(root, "audit-input.yaml", "audit_input", handoff.request)
    input_validation = validate_audit_input(audit_input, handoff=handoff, audit_modules=modules, style_modules=styles)
    selection = _load_audit_runtime_payload(root, "audit-module-selection.yaml", "audit_module_selection", handoff.request)
    selected_ids = [row.get("document_id") for row in selection.get("selected", []) if isinstance(row, Mapping)]
    if selected_ids != modules.document_ids:
        raise AuditPipelineError("AUDIT_SPEC_CONFLICT", "runtime_validation", "Stored Audit module selection is stale", task_id=handoff.task_id)
    report = _load_audit_runtime_payload(root, "audit-report.yaml", "audit_report", handoff.request)
    plan = _load_audit_runtime_payload(root, "revision-plan.yaml", "revision_plan", handoff.request)
    stage = _load_audit_runtime_payload(root, "audit-stage.yaml", "audit_stage", handoff.request)
    report_validation = validate_audit_report(report, audit_input)
    plan_validation = validate_revision_plan(plan, report, audit_input)
    expected_status = "passed" if report_validation["release_allowed"] else "release_blocked"
    if stage.get("status") != expected_status or stage.get("stop_reason") != "STOP_BEFORE_REVISION" or stage.get("revision_executed") is not False or stage.get("release_allowed") is not report_validation["release_allowed"]:
        raise AuditPipelineError("AUDIT_REPORT_INVALID", "runtime_validation", "audit-stage 与 report/revision gate 不一致", task_id=handoff.task_id)
    return {
        "audit_runtime_validation": {
            "status": "passed",
            "audit_run_id": audit_input["metadata"]["audit_run_id"],
            "input": input_validation,
            "report": report_validation,
            "revision_plan": plan_validation,
            "stage": copy.deepcopy(stage),
        }
    }
