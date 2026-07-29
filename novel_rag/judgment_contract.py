from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

import yaml


JUDGMENT_CONTRACT_VERSION = "generation-plan-v1.1"

PROVENANCE_FIELD = "source_trace"
CANONICAL_PROVENANCE_PATH = "outline_coverage.nodes[].source_trace"
FORBIDDEN_NODE_PROVENANCE_PATH = "scenes[].nodes[].source_trace"

REQUIRED_ROOT_FIELDS = (
    "chapter_core",
    "scene_order",
    "scenes",
    "global_budget",
    "protected_elements",
    "compression_targets",
    "deletion_targets",
    "style_permissions",
    "final_validation_targets",
    "outline_coverage",
)
OPTIONAL_ROOT_FIELDS = ("generator_directives",)
ALLOWED_ROOT_FIELDS = frozenset((*REQUIRED_ROOT_FIELDS, *OPTIONAL_ROOT_FIELDS))

REQUIRED_SCENE_FIELDS = ("scene_id", "goal", "viewpoint", "nodes")
OPTIONAL_SCENE_FIELDS = (
    "location", "time", "participants", "opening_state", "immediate_obstacle",
    "turning_point", "ending_state", "transition_to_next", "emotional_curve",
)
ALLOWED_SCENE_FIELDS = frozenset((*REQUIRED_SCENE_FIELDS, *OPTIONAL_SCENE_FIELDS))

REQUIRED_NODE_FIELDS = (
    "node_id", "source_event_id", "event", "primary_function", "secondary_functions",
    "importance", "judgment_basis", "treatment", "merge_with", "relative_weight",
    "max_sentences", "max_paragraphs", "information_release", "allowed_detail",
    "required_effect", "forbidden_treatment",
)
OPTIONAL_NODE_FIELDS = ("required_result", "dialogue_plan", "rendering_authorization")
ALLOWED_NODE_FIELDS = frozenset((*REQUIRED_NODE_FIELDS, *OPTIONAL_NODE_FIELDS))

REQUIRED_COVERAGE_FIELDS = (
    "outline_node_id", "source_order", "source_text", "disposition", "plan_scene_id",
    "plan_node_ids", "merge_target", "importance", "treatment", "required_effect",
    "judgment_basis", PROVENANCE_FIELD,
)
ALLOWED_COVERAGE_FIELDS = frozenset(REQUIRED_COVERAGE_FIELDS)
ALLOWED_COVERAGE_WRAPPER_FIELDS = frozenset(("expected_node_count", "covered_node_count", "nodes"))

IMPORTANCE_ENUM = ("S", "A", "B", "C")
DISPOSITION_ENUM = ("expanded", "preserved", "compressed", "merged", "deferred", "deleted", "blocked")
# `preserve` is an explicit historical compatibility value used by the shipped
# deterministic Foundation fixture. `complete` remains the active A treatment.
TREATMENT_ENUM = ("expand", "complete", "preserve", "compress", "merge", "delete")
PRIMARY_FUNCTION_ENUM = (
    "causal_progress", "information_delivery", "character_revelation", "relationship_change",
    "emotional_build", "threat_escalation", "decision", "turning_point", "payoff",
    "foreshadowing", "transition", "atmosphere_support", "consequence", "setup",
    "关系核心", "信息揭示", "行动推进",
)
INFORMATION_RELEASE_ENUM = (
    "direct_reveal", "partial_reveal", "behavioral_hint", "environmental_hint",
    "character_misread", "result_without_explanation", "defer",
)

COVERAGE_ALIASES = {
    "expected_count": "expected_node_count",
    "covered_count": "covered_node_count",
    "coverage": "nodes",
}


@dataclass(frozen=True)
class JudgmentOutputIssue:
    code: str
    path: str
    message: str
    repairable: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "path": self.path,
            "message": self.message,
            "repairable": self.repairable,
        }


class JudgmentCanonicalizationError(ValueError):
    def __init__(self, issue: JudgmentOutputIssue):
        super().__init__(issue.message)
        self.issue = issue


def generation_plan_transport_schema() -> dict[str, Any]:
    node_properties = {field: {} for field in sorted(ALLOWED_NODE_FIELDS)}
    coverage_properties = {field: {} for field in sorted(ALLOWED_COVERAGE_FIELDS)}
    coverage_properties[PROVENANCE_FIELD] = {"type": "array", "minItems": 1}
    scene_properties = {field: {} for field in sorted(ALLOWED_SCENE_FIELDS)}
    scene_properties["nodes"] = {
        "type": "array",
        "items": {
            "type": "object",
            "required": list(REQUIRED_NODE_FIELDS),
            "properties": node_properties,
            "additionalProperties": False,
        },
    }
    root_properties = {field: {} for field in sorted(ALLOWED_ROOT_FIELDS)}
    root_properties["scenes"] = {
        "type": "array",
        "items": {
            "type": "object",
            "required": list(REQUIRED_SCENE_FIELDS),
            "properties": scene_properties,
            "additionalProperties": False,
        },
    }
    root_properties["outline_coverage"] = {
        "type": "object",
        "required": ["expected_node_count", "covered_node_count", "nodes"],
        "properties": {
            "expected_node_count": {"type": "integer"},
            "covered_node_count": {"type": "integer"},
            "nodes": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": list(REQUIRED_COVERAGE_FIELDS),
                    "properties": coverage_properties,
                    "additionalProperties": False,
                },
            },
        },
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "required": ["generation_plan"],
        "properties": {
            "generation_plan": {
                "type": "object",
                "required": list(REQUIRED_ROOT_FIELDS),
                "properties": root_properties,
                "additionalProperties": False,
            }
        },
        "additionalProperties": False,
    }


def contract_facts() -> dict[str, Any]:
    return {
        "judgment_contract_version": JUDGMENT_CONTRACT_VERSION,
        "root_shape": {"single_root": "generation_plan"},
        "outline_coverage_shape": {
            "type": "mapping",
            "required_fields": ["expected_node_count", "covered_node_count", "nodes"],
        },
        "required_root_fields": list(REQUIRED_ROOT_FIELDS),
        "optional_root_fields": list(OPTIONAL_ROOT_FIELDS),
        "required_scene_fields": list(REQUIRED_SCENE_FIELDS),
        "required_node_fields": list(REQUIRED_NODE_FIELDS),
        "allowed_node_fields": sorted(ALLOWED_NODE_FIELDS),
        "required_coverage_fields": list(REQUIRED_COVERAGE_FIELDS),
        "allowed_coverage_fields": sorted(ALLOWED_COVERAGE_FIELDS),
        "provenance_contract": {
            "field": PROVENANCE_FIELD,
            "canonical_required_path": CANONICAL_PROVENANCE_PATH,
            "forbidden_duplicate_path": FORBIDDEN_NODE_PROVENANCE_PATH,
            "single_source": True,
        },
        "transport_schema": generation_plan_transport_schema(),
        "enums": {
            "importance": list(IMPORTANCE_ENUM),
            "disposition": list(DISPOSITION_ENUM),
            "treatment": list(TREATMENT_ENUM),
            "primary_function": list(PRIMARY_FUNCTION_ENUM),
            "information_release": list(INFORMATION_RELEASE_ENUM),
        },
        "count_fields": ["expected_node_count", "covered_node_count"],
        "coverage_identity_fields": ["outline_node_id"],
        "merge_requirements": ["merge_target", "plan_node_ids"],
        "compression_requirements": ["required_effect"],
        "forbidden_combinations": ["disposition=complete"],
    }


def render_prompt_contract() -> str:
    facts = contract_facts()
    return (
        f"Judgment contract version: {JUDGMENT_CONTRACT_VERSION}.\n"
        f"Allowed disposition enum: {', '.join(DISPOSITION_ENUM)}.\n"
        f"Allowed treatment enum: {', '.join(TREATMENT_ENUM)}.\n"
        f"Allowed importance enum: {', '.join(IMPORTANCE_ENUM)}.\n"
        "`complete` is a treatment only; it is never a disposition and must not be guessed or remapped.\n"
        "Return `outline_coverage` exactly as a mapping with expected_node_count, covered_node_count, and nodes.\n"
        "Each coverage row requires: " + ", ".join(REQUIRED_COVERAGE_FIELDS) + ".\n"
        "Allowed fields for each `scenes[].nodes[]` plan node are exactly: "
        + ", ".join(sorted(ALLOWED_NODE_FIELDS)) + ".\n"
        f"`{PROVENANCE_FIELD}` is canonical and required at `{CANONICAL_PROVENANCE_PATH}`.\n"
        f"`{PROVENANCE_FIELD}` is forbidden at `{FORBIDDEN_NODE_PROVENANCE_PATH}`; never copy provenance into a plan node.\n"
        "Required generation_plan sections: " + ", ".join(facts["required_root_fields"]) + "."
    )


def parse_response(value: Mapping[str, object] | str) -> dict[str, Any]:
    try:
        parsed = yaml.safe_load(value) if isinstance(value, str) else copy.deepcopy(dict(value))
    except yaml.YAMLError as exc:
        raise JudgmentCanonicalizationError(JudgmentOutputIssue(
            "JUDGMENT_OUTPUT_PARSE_FAILED", "$", "Judgment 输出不是合法 JSON/YAML", True
        )) from exc
    if not isinstance(parsed, dict) or set(parsed) != {"generation_plan"} or not isinstance(parsed.get("generation_plan"), dict):
        raise JudgmentCanonicalizationError(JudgmentOutputIssue(
            "JUDGMENT_OUTPUT_PARSE_FAILED", "$", "输出必须只包含 generation_plan 根对象", True
        ))
    return copy.deepcopy(parsed["generation_plan"])


def raw_response_text(value: Mapping[str, object] | str) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, indent=2)


def expected_outline_node_ids(resolved_outline_contract: Mapping[str, Any]) -> list[str]:
    return [
        str(row["node_id"]) for row in resolved_outline_contract.get("outline_nodes", [])
        if isinstance(row, Mapping) and row.get("scope") == "chapter" and row.get("node_id")
    ]


def _validate_coverage_identity(rows: Any, expected_ids: Sequence[str]) -> None:
    if not isinstance(rows, list):
        raise JudgmentCanonicalizationError(JudgmentOutputIssue(
            "JUDGMENT_OUTPUT_CANONICALIZATION_FAILED", "outline_coverage.nodes",
            "outline_coverage.nodes 必须是列表", False,
        ))
    ids = [str(row.get("outline_node_id")) for row in rows if isinstance(row, Mapping)]
    if len(ids) != len(rows):
        raise JudgmentCanonicalizationError(JudgmentOutputIssue(
            "JUDGMENT_OUTPUT_CANONICALIZATION_FAILED", "outline_coverage.nodes",
            "coverage row 必须是映射", False,
        ))
    duplicates = sorted({node_id for node_id in ids if ids.count(node_id) > 1})
    if duplicates:
        raise JudgmentCanonicalizationError(JudgmentOutputIssue(
            "JUDGMENT_OUTPUT_COVERAGE_DUPLICATE", "outline_coverage.nodes",
            f"重复 outline node: {duplicates}", False,
        ))
    unknown = sorted(set(ids) - set(expected_ids))
    if unknown:
        raise JudgmentCanonicalizationError(JudgmentOutputIssue(
            "JUDGMENT_OUTPUT_COVERAGE_UNKNOWN_NODE", "outline_coverage.nodes",
            f"未知 outline node: {unknown}", False,
        ))
    missing = sorted(set(expected_ids) - set(ids))
    if missing:
        raise JudgmentCanonicalizationError(JudgmentOutputIssue(
            "JUDGMENT_OUTPUT_COVERAGE_MISSING_NODE", "outline_coverage.nodes",
            f"缺失 outline node: {missing}", False,
        ))


def canonicalize_generation_plan(
    generation_plan: Mapping[str, Any], expected_ids: Sequence[str]
) -> tuple[dict[str, Any], dict[str, Any]]:
    plan = copy.deepcopy(dict(generation_plan))
    changes: list[dict[str, Any]] = []
    coverage = plan.get("outline_coverage")
    if isinstance(coverage, list):
        _validate_coverage_identity(coverage, expected_ids)
        plan["outline_coverage"] = {
            "expected_node_count": len(expected_ids),
            "covered_node_count": len(expected_ids),
            "nodes": coverage,
        }
        changes.append({"path": "outline_coverage", "operation": "list_to_mapping"})
    elif isinstance(coverage, Mapping):
        wrapper = copy.deepcopy(dict(coverage))
        for alias, canonical in COVERAGE_ALIASES.items():
            if alias not in wrapper:
                continue
            if canonical in wrapper and wrapper[canonical] != wrapper[alias]:
                raise JudgmentCanonicalizationError(JudgmentOutputIssue(
                    "JUDGMENT_OUTPUT_CANONICALIZATION_FAILED", f"outline_coverage.{alias}",
                    f"历史别名 {alias} 与 {canonical} 冲突", False,
                ))
            wrapper[canonical] = wrapper.pop(alias)
            changes.append({"path": f"outline_coverage.{alias}", "operation": f"alias_to_{canonical}"})
        _validate_coverage_identity(wrapper.get("nodes"), expected_ids)
        for name in ("expected_node_count", "covered_node_count"):
            if wrapper.get(name) != len(expected_ids):
                changes.append({"path": f"outline_coverage.{name}", "operation": "derive_from_input"})
            wrapper[name] = len(expected_ids)
        plan["outline_coverage"] = wrapper
    else:
        raise JudgmentCanonicalizationError(JudgmentOutputIssue(
            "JUDGMENT_OUTPUT_CANONICALIZATION_FAILED", "outline_coverage",
            "outline_coverage 必须是 list 或 mapping", False,
        ))
    coverage_rows = plan["outline_coverage"]["nodes"]
    canonical_by_source = {
        str(row.get("outline_node_id")): row
        for row in coverage_rows
        if isinstance(row, Mapping) and row.get("outline_node_id") is not None
    }
    redundant_node_traces: list[tuple[str, dict[str, Any], str]] = []
    scenes = plan.get("scenes")
    if isinstance(scenes, list):
        for scene_index, scene in enumerate(scenes):
            if not isinstance(scene, Mapping) or not isinstance(scene.get("nodes"), list):
                continue
            for node_index, node in enumerate(scene["nodes"]):
                if not isinstance(node, dict) or PROVENANCE_FIELD not in node:
                    continue
                node_path = f"scenes[{scene_index}].nodes[{node_index}].{PROVENANCE_FIELD}"
                source_id = str(node.get("source_event_id") or "")
                canonical_row = canonical_by_source.get(source_id)
                canonical_trace = canonical_row.get(PROVENANCE_FIELD) if canonical_row else None
                if not isinstance(canonical_trace, list) or not canonical_trace or node[PROVENANCE_FIELD] != canonical_trace:
                    raise JudgmentCanonicalizationError(JudgmentOutputIssue(
                        "JUDGMENT_OUTPUT_UNKNOWN_FIELD",
                        node_path,
                        f"未知 node 字段: {PROVENANCE_FIELD}; 仅允许删除与 canonical coverage 完全一致的冗余副本",
                        False,
                    ))
                redundant_node_traces.append((node_path, node, source_id))
    for node_path, node, source_id in redundant_node_traces:
        del node[PROVENANCE_FIELD]
        changes.append({
            "path": node_path,
            "operation": "remove_redundant_provenance",
            "canonical_path": f"outline_coverage.nodes[outline_node_id={source_id}].{PROVENANCE_FIELD}",
            "semantic_change": False,
        })
    return plan, {
        "judgment_contract_version": JUDGMENT_CONTRACT_VERSION,
        "changed": bool(changes),
        "changes": changes,
        "content_preserved": True,
        "semantic_change": False,
    }


def collect_contract_issues(plan: Mapping[str, Any]) -> list[JudgmentOutputIssue]:
    issues: list[JudgmentOutputIssue] = []
    unknown = sorted(set(plan) - ALLOWED_ROOT_FIELDS)
    for field in unknown:
        issues.append(JudgmentOutputIssue("JUDGMENT_OUTPUT_UNKNOWN_FIELD", field, f"未知根字段: {field}", False))
    for field in REQUIRED_ROOT_FIELDS:
        if field not in plan:
            issues.append(JudgmentOutputIssue("JUDGMENT_OUTPUT_INVALID", field, f"缺少必需字段: {field}", True))
    coverage = plan.get("outline_coverage")
    if isinstance(coverage, Mapping):
        for field in sorted(set(coverage) - ALLOWED_COVERAGE_WRAPPER_FIELDS):
            issues.append(JudgmentOutputIssue("JUDGMENT_OUTPUT_UNKNOWN_FIELD", f"outline_coverage.{field}", f"未知 coverage wrapper 字段: {field}", False))
        rows = coverage.get("nodes")
        if isinstance(rows, list):
            for index, row in enumerate(rows):
                path = f"outline_coverage.nodes[{index}]"
                if not isinstance(row, Mapping):
                    issues.append(JudgmentOutputIssue("JUDGMENT_OUTPUT_INVALID", path, "coverage row 必须是映射", False))
                    continue
                for field in sorted(set(row) - ALLOWED_COVERAGE_FIELDS):
                    issues.append(JudgmentOutputIssue("JUDGMENT_OUTPUT_UNKNOWN_FIELD", f"{path}.{field}", f"未知 coverage 字段: {field}", False))
                for field in REQUIRED_COVERAGE_FIELDS:
                    if field not in row:
                        issues.append(JudgmentOutputIssue("JUDGMENT_OUTPUT_INVALID", f"{path}.{field}", f"缺少必需字段: {field}", True))
                for field, enum in (("disposition", DISPOSITION_ENUM), ("importance", IMPORTANCE_ENUM), ("treatment", TREATMENT_ENUM)):
                    if field in row and row.get(field) not in enum:
                        issues.append(JudgmentOutputIssue("JUDGMENT_OUTPUT_INVALID_ENUM", f"{path}.{field}", f"非法 {field}: {row.get(field)}", True))
    scenes = plan.get("scenes")
    if isinstance(scenes, list):
        for scene_index, scene in enumerate(scenes):
            scene_path = f"scenes[{scene_index}]"
            if not isinstance(scene, Mapping):
                issues.append(JudgmentOutputIssue("JUDGMENT_OUTPUT_INVALID", scene_path, "scene 必须是映射", False))
                continue
            for field in sorted(set(scene) - ALLOWED_SCENE_FIELDS):
                issues.append(JudgmentOutputIssue("JUDGMENT_OUTPUT_UNKNOWN_FIELD", f"{scene_path}.{field}", f"未知 scene 字段: {field}", False))
            for field in REQUIRED_SCENE_FIELDS:
                if field not in scene:
                    issues.append(JudgmentOutputIssue("JUDGMENT_OUTPUT_INVALID", f"{scene_path}.{field}", f"缺少必需字段: {field}", True))
            nodes = scene.get("nodes")
            if not isinstance(nodes, list):
                continue
            for node_index, node in enumerate(nodes):
                node_path = f"{scene_path}.nodes[{node_index}]"
                if not isinstance(node, Mapping):
                    issues.append(JudgmentOutputIssue("JUDGMENT_OUTPUT_INVALID", node_path, "node 必须是映射", False))
                    continue
                for field in sorted(set(node) - ALLOWED_NODE_FIELDS):
                    issues.append(JudgmentOutputIssue("JUDGMENT_OUTPUT_UNKNOWN_FIELD", f"{node_path}.{field}", f"未知 node 字段: {field}", False))
                for field in REQUIRED_NODE_FIELDS:
                    if field not in node:
                        issues.append(JudgmentOutputIssue("JUDGMENT_OUTPUT_INVALID", f"{node_path}.{field}", f"缺少必需字段: {field}", True))
                for field, enum in (("importance", IMPORTANCE_ENUM), ("treatment", TREATMENT_ENUM), ("primary_function", PRIMARY_FUNCTION_ENUM)):
                    if field in node and node.get(field) not in enum:
                        issues.append(JudgmentOutputIssue("JUDGMENT_OUTPUT_INVALID_ENUM", f"{node_path}.{field}", f"非法 {field}: {node.get(field)}", True))
                info = node.get("information_release")
                if isinstance(info, Mapping) and info.get("mode") not in INFORMATION_RELEASE_ENUM:
                    issues.append(JudgmentOutputIssue("JUDGMENT_OUTPUT_INVALID_ENUM", f"{node_path}.information_release.mode", f"非法 information release mode: {info.get('mode')}", True))
    return issues


def build_invariant_snapshot(plan: Mapping[str, Any]) -> dict[str, Any]:
    scenes = [scene for scene in plan.get("scenes", []) if isinstance(scene, Mapping)]
    nodes = [node for scene in scenes for node in scene.get("nodes", []) if isinstance(node, Mapping)]
    by_source = {str(node.get("source_event_id")): node for node in nodes}
    ordered_sources = list(by_source)
    node7 = by_source.get(ordered_sources[6], {}) if len(ordered_sources) >= 7 else {}
    node8 = by_source.get(ordered_sources[7], {}) if len(ordered_sources) >= 8 else {}
    coverage = plan.get("outline_coverage", {})
    rows = coverage.get("nodes", []) if isinstance(coverage, Mapping) else []
    return {
        "chapter_core": copy.deepcopy(plan.get("chapter_core")),
        "scene_count": len(scenes),
        "scene_order": copy.deepcopy(plan.get("scene_order")),
        "node_order": [node.get("node_id") for node in nodes],
        "importance": [node.get("importance") for node in nodes],
        "node7_information_release": copy.deepcopy(node7.get("information_release")),
        "node8_priority": {"importance": node8.get("importance"), "relative_weight": node8.get("relative_weight")},
        "merge_mapping": [(row.get("outline_node_id"), row.get("merge_target")) for row in rows if isinstance(row, Mapping)],
        "compression_mapping": [(row.get("outline_node_id"), row.get("required_effect")) for row in rows if isinstance(row, Mapping) and row.get("disposition") == "compressed"],
        "relative_weight": [node.get("relative_weight") for node in nodes],
        "forbidden_reveals": [copy.deepcopy(node.get("forbidden_treatment")) for node in nodes],
        "protected_elements": copy.deepcopy(plan.get("protected_elements")),
    }


def invariant_diff(before: Mapping[str, Any], after: Mapping[str, Any], allowed_paths: Sequence[str]) -> dict[str, Any]:
    left = build_invariant_snapshot(before)
    right = build_invariant_snapshot(after)
    labels = {
        "chapter_core": "chapter_core_changed", "scene_count": "scene_count_changed",
        "scene_order": "scene_order_changed", "node_order": "node_order_changed",
        "importance": "importance_changed", "node7_information_release": "node7_information_release_changed",
        "node8_priority": "node8_priority_changed", "merge_mapping": "merge_mapping_changed",
        "compression_mapping": "compression_mapping_changed", "relative_weight": "relative_weight_changed",
        "forbidden_reveals": "forbidden_reveals_changed", "protected_elements": "protected_elements_changed",
    }
    result = {labels[key]: left[key] != right[key] for key in labels}
    result["allowed_error_paths"] = list(allowed_paths)
    result["semantic_drift"] = any(value is True for key, value in result.items() if key.endswith("_changed"))
    return result
