from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

import yaml

from .config import (
    DOCUMENT_TYPES,
    MODULE_DOCUMENT_TYPES,
    MODULE_TYPES,
    REQUIRED_METADATA,
    STATUSES,
)
from .layout import (
    SHARED_STORY_ID,
    SHARED_TIMELINE_ID,
    STORY_DATA_DIRS,
    SYSTEM_DIRS,
    shared_root,
    stories_root,
    story_root,
)


class DocumentError(ValueError):
    pass


@dataclass(frozen=True)
class RagDocument:
    path: Path
    metadata: dict[str, Any]
    body: Any

    @property
    def document_id(self) -> str:
        explicit = self.metadata.get("document_id")
        if explicit:
            return str(explicit)
        identity = "|".join(
            str(self.metadata.get(k, ""))
            for k in ("story_id", "timeline_id", "document_type", "title", "version")
        )
        return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]

    def searchable_text(self) -> str:
        title = str(self.metadata.get("title", ""))
        return f"{title}\n{_flatten(self.body)}".strip()


def _flatten(value: Any, prefix: str = "") -> str:
    lines: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            label = f"{prefix}.{key}" if prefix else str(key)
            lines.append(_flatten(child, label))
    elif isinstance(value, list):
        for child in value:
            lines.append(_flatten(child, prefix))
    elif value is not None and value != "":
        lines.append(f"{prefix}: {value}" if prefix else str(value))
    return "\n".join(line for line in lines if line)


def load_document(path: Path) -> RagDocument:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise DocumentError(f"无法读取 YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise DocumentError("文档根节点必须是映射")
    metadata = data.get("metadata")
    if not isinstance(metadata, dict):
        raise DocumentError("缺少 metadata 映射")
    body = {key: value for key, value in data.items() if key != "metadata"}
    return RagDocument(path=path, metadata=metadata, body=body)


def validate_document(document: RagDocument) -> list[str]:
    metadata = document.metadata
    errors = [f"metadata.{key} 为必填字段" for key in REQUIRED_METADATA if metadata.get(key) in (None, "")]
    if metadata.get("document_type") not in DOCUMENT_TYPES:
        errors.append(f"无效 document_type: {metadata.get('document_type')!r}")
    if metadata.get("status") not in STATUSES:
        errors.append(f"无效 status: {metadata.get('status')!r}")
    module_type = metadata.get("module_type")
    if module_type is not None and module_type not in MODULE_TYPES:
        errors.append(f"无效 module_type: {module_type!r}")
    expected_module_type = MODULE_DOCUMENT_TYPES.get(str(metadata.get("document_type", "")))
    if expected_module_type:
        for key in ("module_type", "priority", "enforcement"):
            if metadata.get(key) in (None, ""):
                errors.append(f"{metadata.get('document_type')} 必须包含 metadata.{key}")
        if module_type not in (None, "", expected_module_type):
            errors.append(
                f"{metadata.get('document_type')} 的 module_type 必须为 {expected_module_type!r}"
            )
    if metadata.get("document_type") == "character_state":
        if not metadata.get("character_id"):
            errors.append("character_state 必须包含 metadata.character_id")
        if not metadata.get("variant_id"):
            errors.append("character_state 必须包含 metadata.variant_id")
    if metadata.get("document_type") == "outline":
        errors.extend(_validate_outline_metadata_and_body(document))
    if metadata.get("document_type") == "generator_spec":
        errors.extend(_validate_generator_spec(document))
    if metadata.get("document_type") == "audit_spec":
        errors.extend(_validate_audit_spec(document))
    return errors


def _nested_keys(value: Any) -> set[str]:
    keys: set[str] = set()
    if isinstance(value, dict):
        for key, child in value.items():
            keys.add(str(key))
            keys.update(_nested_keys(child))
    elif isinstance(value, list):
        for child in value:
            keys.update(_nested_keys(child))
    return keys


def _validate_generator_spec(document: RagDocument) -> list[str]:
    metadata = document.metadata
    errors: list[str] = []
    for key in ("generator_id", "generator_scope", "task_type", "scene_type"):
        if metadata.get(key) in (None, ""):
            errors.append(f"generator_spec 必须包含 metadata.{key}")
    if metadata.get("generator_scope") not in {"global", "story", "timeline", "task", "scene"}:
        errors.append(f"无效 generator_scope: {metadata.get('generator_scope')!r}")
    if metadata.get("enforcement") not in {"mandatory", "preferred", "advisory"}:
        errors.append(f"无效 generator enforcement: {metadata.get('enforcement')!r}")
    if metadata.get("status") not in {"active", "draft", "deprecated", "archived"}:
        errors.append("generator_spec status 只能是 active/draft/deprecated/archived")
    if metadata.get("generator_scope") == "global" and (
        metadata.get("story_id") != "__shared__" or metadata.get("timeline_id") != "global"
    ):
        errors.append("global Generator Spec 必须属于 __shared__/global")
    if metadata.get("generator_scope") in {"story", "timeline"} and metadata.get("story_id") == "__shared__":
        errors.append("story/timeline Generator Spec 不得伪装成 shared 文档")

    generator = document.body.get("generator") if isinstance(document.body, dict) else None
    if not isinstance(generator, dict):
        return [*errors, "generator_spec 必须包含 generator 映射"]
    for key in ("purpose", "budget_policy", "node_coverage_policy", "style_application_policy", "output_contract"):
        if generator.get(key) in (None, "", [], {}):
            errors.append(f"generator.{key} 不能为空")
    for key in (
        "required_inputs", "preconditions", "skeleton_protocol", "rendering_protocol",
        "dialogue_protocol", "action_protocol", "emotion_protocol", "exposition_protocol",
        "prohibited_actions", "completion_checks",
    ):
        if not isinstance(generator.get(key), list):
            errors.append(f"generator.{key} 必须是列表")
    if not generator.get("required_inputs"):
        errors.append("generator.required_inputs 不能为空")
    if not generator.get("prohibited_actions"):
        errors.append("generator.prohibited_actions 不能为空")
    if not generator.get("completion_checks"):
        errors.append("generator.completion_checks 不能为空")
    stage = generator.get("stage")
    if not isinstance(stage, dict) or stage.get("type") not in {"master", "skeleton", "rendering", "protocol"}:
        errors.append("generator.stage.type 必须是 master/skeleton/rendering/protocol")
    applicable = generator.get("applicable_when")
    if not isinstance(applicable, dict):
        errors.append("generator.applicable_when 必须是映射")
    else:
        for key in ("task_types", "scene_types", "importance_levels", "treatments"):
            if not isinstance(applicable.get(key), list) or not applicable.get(key):
                errors.append(f"generator.applicable_when.{key} 必须是非空列表")
    if not isinstance(generator.get("output_contract"), dict):
        errors.append("generator.output_contract 必须是可解析映射")
    forbidden_runtime_keys = {
        "generator_input", "generation_plan", "execution_contract", "draft_metadata",
        "draft_coverage", "skeleton_draft", "rendered_draft", "runtime_output",
        "chapter_text", "production_text",
    }
    leaked = _nested_keys(generator) & forbidden_runtime_keys
    if leaked:
        errors.append(f"Generator Spec 混入一次性 runtime 内容: {sorted(leaked)}")
    return errors


AUDIT_DIMENSIONS = (
    "ruler_compliance",
    "outline_canon",
    "continuity",
    "character",
    "judgment_execution",
    "structure",
    "style",
    "wording",
)
AUDIT_SEVERITIES = {"critical", "major", "moderate", "minor", "cosmetic"}
AUDIT_FALLBACKS = {
    "ruler", "judgment", "generator_skeleton", "generator_rendering", "local_revision", "none"
}


def _validate_audit_spec(document: RagDocument) -> list[str]:
    metadata = document.metadata
    errors: list[str] = []
    for key in ("audit_id", "audit_scope", "dimension", "task_type", "scene_type"):
        if metadata.get(key) in (None, ""):
            errors.append(f"audit_spec 必须包含 metadata.{key}")
    scope = metadata.get("audit_scope")
    if scope not in {"global", "story", "timeline", "task", "scene", "dimension"}:
        errors.append(f"无效 audit_scope: {scope!r}")
    dimension = metadata.get("dimension")
    if dimension not in {"master", *AUDIT_DIMENSIONS}:
        errors.append(f"无效 audit dimension: {dimension!r}")
    if metadata.get("enforcement") not in {"mandatory", "preferred", "advisory"}:
        errors.append(f"无效 audit enforcement: {metadata.get('enforcement')!r}")
    if metadata.get("status") not in {"active", "draft", "deprecated", "archived"}:
        errors.append("audit_spec status 只能是 active/draft/deprecated/archived")
    if scope in {"global", "dimension"} and (
        metadata.get("story_id") != "__shared__" or metadata.get("timeline_id") != "global"
    ):
        errors.append("global/dimension Audit Spec 必须属于 __shared__/global")
    if scope in {"story", "timeline"} and metadata.get("story_id") == "__shared__":
        errors.append("story/timeline Audit Spec 不得伪装成 shared 文档")
    if scope in {"task", "scene"} and metadata.get("story_id") == "__shared__" and metadata.get("timeline_id") != "global":
        errors.append("shared task/scene Audit Spec 必须使用 global timeline")

    audit = document.body.get("audit") if isinstance(document.body, dict) else None
    if not isinstance(audit, dict):
        return [*errors, "audit_spec 必须包含 audit 映射"]
    for key in (
        "purpose", "evidence_policy", "severity_policy", "threshold_policy", "auto_fix_policy",
        "fallback_policy", "rerun_conditions", "report_contract", "revision_contract",
    ):
        if audit.get(key) in (None, "", [], {}):
            errors.append(f"audit.{key} 不能为空")
    for key in ("required_inputs", "dimensions", "checks", "prohibited_fixes", "completion_criteria"):
        if not isinstance(audit.get(key), list) or not audit.get(key):
            errors.append(f"audit.{key} 必须是非空列表")
    required_inputs = audit.get("required_inputs", [])
    if isinstance(required_inputs, list) and (
        any(not isinstance(value, str) or not value.strip() for value in required_inputs)
        or len(required_inputs) != len(set(required_inputs))
    ):
        errors.append("audit.required_inputs 必须是唯一非空字符串列表")

    applicable = audit.get("applicable_when")
    if not isinstance(applicable, dict):
        errors.append("audit.applicable_when 必须是映射")
    else:
        for key in ("task_types", "scene_types", "dimensions"):
            if not isinstance(applicable.get(key), list) or not applicable.get(key):
                errors.append(f"audit.applicable_when.{key} 必须是非空列表")

    dimensions = audit.get("dimensions", [])
    if isinstance(dimensions, list):
        invalid = [value for value in dimensions if value not in {"master", *AUDIT_DIMENSIONS}]
        if invalid:
            errors.append(f"audit.dimensions 包含无效值: {invalid}")
        if metadata.get("audit_id") == "audit-master" and tuple(dimensions) != AUDIT_DIMENSIONS:
            errors.append("audit-master 必须按固定顺序声明八层审计")
        if dimension != "master" and dimensions != [dimension]:
            errors.append("dimension Audit Spec 只能声明自己的审计维度")

    checks = audit.get("checks", [])
    seen_checks: set[str] = set()
    if isinstance(checks, list):
        for index, check in enumerate(checks):
            if not isinstance(check, dict):
                errors.append(f"audit.checks[{index}] 必须是映射")
                continue
            check_id = str(check.get("check_id", ""))
            if not check_id or not check.get("description"):
                errors.append(f"audit.checks[{index}] 缺少 check_id/description")
            elif check_id in seen_checks:
                errors.append(f"audit.checks 重复 check_id: {check_id}")
            seen_checks.add(check_id)
            if check.get("check_mode") not in {"static", "semantic", "hybrid"}:
                errors.append(f"audit.checks[{index}] check_mode 必须是 static/semantic/hybrid")
            if check.get("default_severity") not in AUDIT_SEVERITIES:
                errors.append(f"audit.checks[{index}] default_severity 无效")

    fallback_policy = audit.get("fallback_policy")
    if isinstance(fallback_policy, dict):
        allowed = fallback_policy.get("allowed")
        if not isinstance(allowed, list) or not allowed or set(allowed) - AUDIT_FALLBACKS:
            errors.append("audit.fallback_policy.allowed 必须是合法非空列表")
        if fallback_policy.get("default") not in AUDIT_FALLBACKS:
            errors.append("audit.fallback_policy.default 无效")
    auto_fix = audit.get("auto_fix_policy")
    if isinstance(auto_fix, dict):
        if auto_fix.get("critical") is not False or auto_fix.get("major") is not False:
            errors.append("critical/major 不得自动修复")
        cosmetic_auto = auto_fix.get("cosmetic")
        if isinstance(cosmetic_auto, str) and cosmetic_auto in {"ruler", "judgment", "generator_skeleton", "generator_rendering"}:
            errors.append("cosmetic 不得触发上游自动修复")
    if dimension in {"style", "wording"} and isinstance(fallback_policy, dict):
        allowed = set(fallback_policy.get("allowed", []))
        if allowed & {"ruler", "judgment"}:
            errors.append("style/wording 不得把局部问题直接回退到 Ruler/Judgment")

    factual_dimensions = {"ruler_compliance", "outline_canon", "continuity", "character", "judgment_execution"}
    if scope in {"story", "timeline", "task", "scene"} and dimension in factual_dimensions:
        if metadata.get("enforcement") != "mandatory" or audit.get("preserve_mandatory_checks") is not True:
            errors.append("事实类 override 必须保持 mandatory checks")

    forbidden_runtime_keys = {
        "audit_input", "audit_report", "revision_plan", "audit_run_id", "issues",
        "draft_spans", "ordered_actions", "runtime_output", "chapter_text", "production_text",
    }
    leaked = _nested_keys(audit) & forbidden_runtime_keys
    if leaked:
        errors.append(f"Audit Spec 混入一次性 runtime 内容: {sorted(leaked)}")
    forbidden_mutations = {
        "modify_execution_contract", "write_execution_contract", "modify_generation_plan",
        "write_generation_plan", "overwrite_rendered_draft", "modify_ruler_hard_contract",
        "write_history", "write_state", "write_outline", "write_canon",
    }
    unsafe = sorted(
        key for row in _walk_dicts(audit) for key, value in row.items()
        if str(key) in forbidden_mutations and value not in (False, None, "", "forbidden")
    )
    if unsafe:
        errors.append(f"Audit Spec 不得授权修改合同、草稿或正式资料: {unsafe}")
    rerun = audit.get("rerun_conditions")
    if isinstance(rerun, dict):
        cosmetic_target = rerun.get("cosmetic")
        if isinstance(cosmetic_target, str) and cosmetic_target in {"ruler", "judgment", "generator_skeleton", "generator_rendering"}:
            errors.append("cosmetic issue 不得触发 Ruler/Judgment/Generator 重跑")
    return errors


def _walk_dicts(value: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if isinstance(value, dict):
        rows.append(value)
        for child in value.values():
            rows.extend(_walk_dicts(child))
    elif isinstance(value, list):
        for child in value:
            rows.extend(_walk_dicts(child))
    return rows


def _coordinate_value(metadata: dict[str, Any], key: str) -> int | None:
    value = metadata.get(key)
    if value in (None, ""):
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return -1
    return value


def _validate_outline_metadata_and_body(document: RagDocument) -> list[str]:
    metadata = document.metadata
    errors: list[str] = []
    level = metadata.get("outline_level")
    if level not in {"series", "volume", "chapter", "scene"}:
        errors.append(f"无效 outline_level: {level!r}")
        return errors
    if metadata.get("status") not in {"active", "draft", "deprecated", "archived"}:
        errors.append("outline status 只能是 active/draft/deprecated/archived")
    for key in ("outline_id", "document_key", "source_hash"):
        if metadata.get(key) in (None, ""):
            errors.append(f"outline 必须包含 metadata.{key}")

    volume = _coordinate_value(metadata, "volume")
    chapter = _coordinate_value(metadata, "chapter")
    scene = _coordinate_value(metadata, "scene")
    for key, value in (("volume", volume), ("chapter", chapter), ("scene", scene)):
        if value == -1:
            errors.append(f"metadata.{key} 必须是非负整数或为空")
    if level == "series" and any(value not in (None, -1) for value in (volume, chapter, scene)):
        errors.append("series outline 不得包含 volume/chapter/scene 坐标")
    if level == "volume":
        if volume is None:
            errors.append("volume outline 必须包含 metadata.volume")
        if chapter not in (None, -1) or scene not in (None, -1):
            errors.append("volume outline 不得包含 chapter/scene 坐标")
    if level == "chapter":
        if volume is None or chapter is None:
            errors.append("chapter outline 必须包含 metadata.volume 和 metadata.chapter")
        if scene not in (None, -1):
            errors.append("chapter outline 不得包含 metadata.scene 坐标")
    if level == "scene" and (volume is None or chapter is None or scene is None):
        errors.append("scene outline 必须包含 metadata.volume、metadata.chapter 和 metadata.scene")

    outline = document.body.get("outline") if isinstance(document.body, dict) else None
    if not isinstance(outline, dict):
        errors.append("outline 文档必须包含 outline 映射")
        return errors
    list_fields = (
        "goals", "must_happen", "must_preserve", "should_happen", "may_happen",
        "must_not_happen", "required_events", "required_order", "required_dialogue",
        "required_images", "required_reveals", "forbidden_reveals", "character_changes",
        "relationship_changes", "future_hooks", "nodes", "overrides",
    )
    for key in list_fields:
        if key in outline and not isinstance(outline[key], list):
            errors.append(f"outline.{key} 必须是列表")
    if "scene_context" in outline and not isinstance(outline["scene_context"], dict):
        errors.append("outline.scene_context 必须是映射")
    if "resolved_outline_contract" in document.body:
        errors.append("resolved_outline_contract 是 runtime 产物，不能作为 outline 导入")
    return errors


def _iter_yaml_files(root: Path) -> Iterator[Path]:
    if root.exists():
        yield from sorted(root.rglob("*.yaml"))
        yield from sorted(root.rglob("*.yml"))


def iter_shared_documents(library_root: Path) -> Iterator[Path]:
    root = shared_root(library_root)
    for dirname in SYSTEM_DIRS:
        yield from _iter_yaml_files(root / dirname)


def iter_story_documents(library_root: Path, story_id: str) -> Iterator[Path]:
    root = story_root(library_root, story_id)
    for dirname in STORY_DATA_DIRS:
        yield from _iter_yaml_files(root / dirname)
    overrides = root / "system-overrides"
    for dirname in SYSTEM_DIRS:
        yield from _iter_yaml_files(overrides / dirname)


def registered_story_ids(library_root: Path) -> list[str]:
    data = _read_yaml(library_root / "registry" / "stories.yaml")
    return [str(item["story_id"]) for item in data.get("stories", []) if item.get("story_id")]


def iter_documents(library_root: Path) -> Iterator[Path]:
    yield from iter_shared_documents(library_root)
    for story_id in registered_story_ids(library_root):
        yield from iter_story_documents(library_root, story_id)


def unregistered_story_directories(library_root: Path) -> list[Path]:
    root = stories_root(library_root)
    registered = set(registered_story_ids(library_root))
    if not root.exists():
        return []
    return sorted(path for path in root.iterdir() if path.is_dir() and path.name not in registered)


def legacy_document_directories(library_root: Path) -> list[Path]:
    values: list[Path] = []
    for dirname in (*STORY_DATA_DIRS, *SYSTEM_DIRS):
        root = library_root / dirname
        if root.exists():
            values.append(root)
    return values


def registry_values(library_root: Path) -> tuple[set[str], set[tuple[str, str]]]:
    stories_data = _read_yaml(library_root / "registry" / "stories.yaml")
    stories = {str(item["story_id"]) for item in stories_data.get("stories", []) if item.get("story_id")}
    timelines: set[tuple[str, str]] = set()
    for story_id in stories:
        timelines_data = _read_yaml(story_root(library_root, story_id) / "registry" / "timelines.yaml")
        timelines.update(
            (str(item["story_id"]), str(item["timeline_id"]))
            for item in timelines_data.get("timelines", [])
            if item.get("story_id") and item.get("timeline_id")
        )
    timelines.add((SHARED_STORY_ID, SHARED_TIMELINE_ID))
    return stories, timelines


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    value = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return value if isinstance(value, dict) else {}


def read_yaml_mapping(path: Path) -> dict[str, Any]:
    return _read_yaml(path)


def metadata_json(metadata: dict[str, Any]) -> str:
    return json.dumps(metadata, ensure_ascii=False, sort_keys=True)
