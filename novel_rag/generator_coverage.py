from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal, ROUND_FLOOR
from typing import Any, Literal, Mapping, Sequence

import yaml


COVERAGE_CONTRACT_VERSION = "generator-draft-coverage-v1.0"
COVERAGE_STAGES = ("skeleton", "rendering")
COVERAGE_STATUSES = (
    "covered",
    "merged",
    "compressed",
    "omitted",
    "forbidden",
    "missing_in_draft",
)
IMPORTANCE_ENUM = ("S", "A", "B", "C")
TREATMENT_ENUM = ("expand", "preserve", "compress", "merge", "omit")
AUTHORIZATION_ENUM = (
    "core_enhancement",
    "controlled_enhancement",
    "preserve_only",
    "compression_only",
    "omit_only",
)

COMPRESSION_TREATMENTS = frozenset(("compress", "merge"))
COMPRESSION_RATIO = Decimal("0.85")
NON_COMPRESSION_RATIO = Decimal("1.00")
BUDGET_ROUNDING_MODE = "floor"

# These are separate policies even while their current numeric values match.
# Keeping the names distinct prevents a future change to one policy from
# silently changing another.  All integer caps are produced by the helpers
# below so Prompt and validators never reimplement the arithmetic.
B_PLANNED_GROWTH_RATIO = Decimal("1.10")
RENDERING_B_RELATIVE_GROWTH_RATIO = Decimal("1.10")
RENDERING_MERGE_COMPRESS_RELATIVE_GROWTH_RATIO = Decimal("1.10")
RENDERING_PRESERVE_ONLY_A_RELATIVE_GROWTH_RATIO = Decimal("1.12")

ROOT_REQUIRED_FIELDS = (
    "contract_version",
    "task_id",
    "story_id",
    "timeline_id",
    "stage",
    "generation_plan_id",
    "generation_plan_sha256",
    "draft_hash",
    "node_count",
    "nodes",
)
ROOT_OPTIONAL_FIELDS = ("inherited_from_skeleton",)
NODE_REQUIRED_FIELDS = (
    "plan_node_id",
    "outline_node_ids",
    "importance",
    "treatment",
    "merge_with",
    "authorization",
    "status",
    "output_spans",
    "actual_size",
    "budget",
    "deviations",
    "source_trace",
)

ROOT_ALIASES = {"items": "nodes"}
NODE_ALIASES = {
    "node_id": "plan_node_id",
    "outline_node_id": "outline_node_ids",
    "content_span": "output_spans",
    "output_span": "output_spans",
}


def stable_json_hash(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def flatten_plan_nodes(generation_plan: Mapping[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    scenes = generation_plan.get("scenes", [])
    if not isinstance(scenes, list):
        return result
    for scene in scenes:
        if isinstance(scene, Mapping) and isinstance(scene.get("nodes"), list):
            result.extend(copy.deepcopy(dict(node)) for node in scene["nodes"] if isinstance(node, Mapping))
    return result


def merge_targets(value: Any) -> tuple[str, ...]:
    """Return the explicit merge targets without inventing any relationship.

    Active generation plans use an ordered list, while older validated fixtures
    used a scalar or null.  Draft coverage must preserve the plan's exact value;
    this helper only gives validators a common read-only view of either shape.
    """
    if isinstance(value, list):
        return tuple(str(item) for item in value if item not in (None, ""))
    if value in (None, ""):
        return ()
    return (str(value),)


def _merge_component_key(plan_by_id: Mapping[str, Mapping[str, Any]], node_id: str) -> str:
    pending = [node_id]
    connected: set[str] = set()
    while pending:
        current = pending.pop()
        if current in connected:
            continue
        connected.add(current)
        direct = merge_targets(plan_by_id.get(current, {}).get("merge_with"))
        reverse = tuple(
            candidate
            for candidate, plan in plan_by_id.items()
            if current in merge_targets(plan.get("merge_with"))
        )
        pending.extend(target for target in (*direct, *reverse) if target in plan_by_id)
    return "|".join(sorted(connected))


def expected_authorization(node: Mapping[str, Any]) -> str:
    importance = str(node.get("importance"))
    if importance == "S":
        return "core_enhancement"
    if importance == "A":
        explicit = node.get("rendering_authorization")
        if explicit in {True, "controlled", "enhance", "authorized", "explicit"}:
            return "controlled_enhancement"
        fields = (node.get("allowed_detail"), node.get("information_release"), node.get("primary_function"))
        values: list[str] = []
        for field in fields:
            if isinstance(field, str):
                values.append(field)
            elif isinstance(field, list):
                values.extend(str(value) for value in field if value not in (None, ""))
            elif isinstance(field, Mapping):
                values.extend(str(value) for value in field.values() if value not in (None, ""))
        combined = " ".join(values).lower()
        if any(marker in combined for marker in ("controlled_rendering", "controlled_information_release", "授权强化", "受控强化")):
            return "controlled_enhancement"
        return "preserve_only"
    if importance == "B":
        return "compression_only"
    return "omit_only"


def planned_chars(generator_input: Mapping[str, Any]) -> dict[str, int]:
    nodes = flatten_plan_nodes(generator_input.get("generation_plan", {}))
    target = generator_input.get("generation_plan", {}).get("global_budget", {}).get("target_length")
    if not isinstance(target, (int, float)) or target <= 0:
        target = generator_input.get("metadata", {}).get("target_length")
    if not isinstance(target, (int, float)) or target <= 0:
        target = 4000
    visible = [node for node in nodes if node.get("importance") != "C"]
    total_weight = sum(float(node.get("relative_weight", 1) or 1) for node in visible) or 1.0
    result: dict[str, int] = {}
    for node in nodes:
        node_id = str(node.get("node_id"))
        if node.get("importance") == "C":
            result[node_id] = 0
        else:
            result[node_id] = max(1, round(float(target) * float(node.get("relative_weight", 1) or 1) / total_weight))
    return result


def effective_node_budget(planned: int, treatment: Any) -> dict[str, Any]:
    """Return the single authoritative per-node compression budget.

    Character limits are integers.  The effective cap is always rounded down
    so prompt, runtime payloads, and validation cannot disagree at a fractional
    boundary (for example 104 * 0.85 = 88.4 becomes 88).
    """
    planned_value = max(0, int(planned))
    ratio = COMPRESSION_RATIO if str(treatment) in COMPRESSION_TREATMENTS else NON_COMPRESSION_RATIO
    effective = int((Decimal(planned_value) * ratio).to_integral_value(rounding=ROUND_FLOOR))
    return {
        "planned_chars": planned_value,
        "compression_ratio": float(ratio),
        "effective_max_chars": effective,
    }


def expected_budget(generator_input: Mapping[str, Any], node: Mapping[str, Any]) -> dict[str, Any]:
    node_id = str(node.get("node_id"))
    budget = effective_node_budget(
        planned_chars(generator_input).get(node_id, 0),
        node.get("treatment"),
    )
    return {
        **budget,
        "max_sentences": node.get("max_sentences"),
        "max_paragraphs": node.get("max_paragraphs"),
        "relative_weight": node.get("relative_weight"),
    }


def _floor_growth_cap(baseline: int, ratio: Decimal) -> int:
    return int((Decimal(max(0, int(baseline))) * ratio).to_integral_value(rounding=ROUND_FLOOR))


def compute_planned_node_budget(
    *,
    importance: Any,
    treatment: Any,
    planned_chars: int,
    effective_max_chars: int,
) -> dict[str, Any]:
    """Return the authoritative plan-relative enforcement budget.

    The B/planned rule and the compression rule are independent policies.
    They happen to overlap for a B compress/merge node, so the effective cap
    is the minimum of every policy that actually applies.
    """

    importance_value = str(importance)
    treatment_value = str(treatment)
    planned_value = max(0, int(planned_chars))
    effective_value = max(0, int(effective_max_chars))
    b_applies = importance_value == "B"
    compression_applies = treatment_value in COMPRESSION_TREATMENTS
    b_max = _floor_growth_cap(planned_value, B_PLANNED_GROWTH_RATIO) if b_applies else None
    caps = [value for value in (
        effective_value if compression_applies else None,
        b_max,
    ) if value is not None]
    return {
        "planned_chars": planned_value,
        "effective_max_chars": effective_value,
        "compression_budget_applies": compression_applies,
        "b_planned_growth_ratio": float(B_PLANNED_GROWTH_RATIO) if b_applies else None,
        "b_planned_growth_max_chars": b_max,
        "planned_effective_max_chars": min(caps) if caps else None,
        "rounding_mode": BUDGET_ROUNDING_MODE,
    }


def compute_rendering_node_budget(
    *,
    importance: Any,
    treatment: Any,
    planned_chars: int,
    effective_max_chars: int,
    skeleton_actual_size: int | None,
    authorization: Any = None,
) -> dict[str, Any]:
    """Return the single authoritative Rendering growth budget contract.

    Relative-growth policies remain independently named.  The summarized
    rendering_growth_ratio/relative_growth_max_chars pair represents the
    tightest applicable relative policy, while rendering_growth_constraints
    preserves every policy for diagnostics and Prompt transparency.
    """

    planned_budget = compute_planned_node_budget(
        importance=importance,
        treatment=treatment,
        planned_chars=planned_chars,
        effective_max_chars=effective_max_chars,
    )
    importance_value = str(importance)
    treatment_value = str(treatment)
    authorization_value = str(authorization)
    baseline = None if skeleton_actual_size is None else max(0, int(skeleton_actual_size))
    policies: list[tuple[str, Decimal]] = []
    if importance_value == "B":
        policies.append(("b_importance", RENDERING_B_RELATIVE_GROWTH_RATIO))
    if treatment_value in COMPRESSION_TREATMENTS:
        policies.append(("merge_compress", RENDERING_MERGE_COMPRESS_RELATIVE_GROWTH_RATIO))
    if importance_value == "A" and authorization_value == "preserve_only":
        policies.append(("a_preserve_only", RENDERING_PRESERVE_ONLY_A_RELATIVE_GROWTH_RATIO))
    constraints = [
        {
            "policy": policy,
            "ratio": float(ratio),
            "max_chars": None if baseline is None else _floor_growth_cap(max(1, baseline), ratio),
        }
        for policy, ratio in policies
    ]
    complete_constraints = [row for row in constraints if row["max_chars"] is not None]
    tightest = min(complete_constraints, key=lambda row: (int(row["max_chars"]), str(row["policy"]))) if complete_constraints else None
    relative_max = int(tightest["max_chars"]) if tightest is not None else None
    caps = [
        value for value in (
            planned_budget["planned_effective_max_chars"],
            relative_max,
        ) if value is not None
    ]
    return {
        **planned_budget,
        "skeleton_actual_size": baseline,
        "rendering_growth_constraints": constraints,
        "rendering_growth_ratio": float(tightest["ratio"]) if tightest is not None else None,
        "relative_growth_max_chars": relative_max,
        "rendering_effective_max_chars": min(caps) if caps else None,
        "instruction": "rendered coverage actual_size must not exceed rendering_effective_max_chars",
    }


def coverage_contract_facts() -> dict[str, Any]:
    return {
        "contract_version": COVERAGE_CONTRACT_VERSION,
        "schema_location": "novel_rag.generator_coverage.draft_coverage_schema",
        "validator_location": "novel_rag.generator_coverage.validate_draft_coverage",
        "parser_location": "novel_rag.generator._parse_stage_output",
        "prompt_location": "novel_rag.generator_coverage.render_coverage_prompt_contract",
        "root_shape": "draft_coverage mapping",
        "nodes_shape": "ordered list; exactly one row per generation_plan node",
        "required_root_fields": list(ROOT_REQUIRED_FIELDS),
        "required_node_fields": list(NODE_REQUIRED_FIELDS),
        "status_enum": list(COVERAGE_STATUSES),
        "importance_enum": list(IMPORTANCE_ENUM),
        "treatment_enum": list(TREATMENT_ENUM),
        "authorization_enum": list(AUTHORIZATION_ENUM),
        "coverage_disposition_enum": list(COVERAGE_STATUSES),
        "span_representation": {"type": "character_range", "base": "character", "indexing": "zero_based", "end": "exclusive"},
        "merge_rules": "copy merge_with exactly from generation_plan (active shape is an ordered string list; legacy scalar/null remains valid); merged rows share identical output_spans with every named target",
        "compression_rules": {
            "treatments": sorted(COMPRESSION_TREATMENTS),
            "compression_ratio": float(COMPRESSION_RATIO),
            "effective_max_chars_formula": "floor(planned_chars * compression_ratio)",
            "rounding_mode": BUDGET_ROUNDING_MODE,
            "enforcement": "merge/compress actual_size must be <= effective_max_chars",
            "source": "novel_rag.generator_coverage.effective_node_budget",
        },
        "c_node_rules": "status is omitted or forbidden and output_spans is empty",
        "authorization_rules": "copied exactly from the validated generation_plan-derived authorization",
        "multiple_spans_per_node": True,
        "shared_span_for_merged_nodes": True,
        "actual_size": "sum(end-start) over non-overlapping zero-based, end-exclusive Python character spans",
        "shared_by_stages": list(COVERAGE_STAGES),
    }


def draft_coverage_schema(*, stage: str | None = None) -> dict[str, Any]:
    stage_enum = [stage] if stage in COVERAGE_STAGES else list(COVERAGE_STAGES)
    required_root_fields = list(ROOT_REQUIRED_FIELDS)
    if stage == "rendering":
        required_root_fields.append("inherited_from_skeleton")
    span_schema = {
        "type": "object",
        "required": ["start", "end"],
        "additionalProperties": False,
        "properties": {"start": {"type": "integer", "minimum": 0}, "end": {"type": "integer", "minimum": 1}},
    }
    node_schema = {
        "type": "object",
        "required": list(NODE_REQUIRED_FIELDS),
        "additionalProperties": False,
        "properties": {
            "plan_node_id": {"type": "string", "minLength": 1},
            "outline_node_ids": {"type": "array", "items": {"type": "string"}, "minItems": 1},
            "importance": {"type": "string", "enum": list(IMPORTANCE_ENUM)},
            "treatment": {"type": "string", "enum": list(TREATMENT_ENUM)},
            "merge_with": {"type": ["array", "string", "null"], "items": {"type": "string"}},
            "authorization": {"type": "string", "enum": list(AUTHORIZATION_ENUM)},
            "status": {"type": "string", "enum": list(COVERAGE_STATUSES)},
            "output_spans": {"type": "array", "items": span_schema},
            "actual_size": {"type": "integer", "minimum": 0},
            "budget": {
                "type": "object",
                "required": [
                    "planned_chars", "compression_ratio", "effective_max_chars",
                    "max_sentences", "max_paragraphs", "relative_weight",
                ],
                "additionalProperties": False,
                "properties": {
                    "planned_chars": {"type": "integer", "minimum": 0},
                    "compression_ratio": {"type": "number", "minimum": 0, "maximum": 1},
                    "effective_max_chars": {"type": "integer", "minimum": 0},
                    "max_sentences": {"type": ["integer", "null"]},
                    "max_paragraphs": {"type": ["integer", "null"]},
                    "relative_weight": {"type": ["integer", "number"]},
                },
            },
            "deviations": {"type": "array"},
            "source_trace": {"type": "array", "minItems": 1},
        },
    }
    return {
        "type": "object",
        "required": required_root_fields,
        "additionalProperties": False,
        "properties": {
            "contract_version": {"type": "string", "const": COVERAGE_CONTRACT_VERSION},
            "task_id": {"type": "string", "minLength": 1},
            "story_id": {"type": "string", "minLength": 1},
            "timeline_id": {"type": "string", "minLength": 1},
            "stage": {"type": "string", "enum": stage_enum},
            "generation_plan_id": {"type": "string", "minLength": 1},
            "generation_plan_sha256": {"type": "string", "minLength": 64, "maxLength": 64},
            "draft_hash": {"type": "string", "minLength": 64, "maxLength": 64},
            "node_count": {"type": "integer", "minimum": 0},
            "nodes": {"type": "array", "items": node_schema},
            "inherited_from_skeleton": {"type": ["string", "null"]},
        },
    }


def generator_stage_output_schema(root: str, stage: Literal["skeleton", "rendering"]) -> dict[str, Any]:
    return {
        "type": "object",
        "required": [root],
        "additionalProperties": False,
        "properties": {
            root: {
                "type": "object",
                "required": ["draft_metadata", "content", "draft_coverage", "declarations", "factual_events"],
                "additionalProperties": False,
                "properties": {
                    "draft_metadata": {"type": "object"},
                    "content": {"type": "string"},
                    "draft_coverage": draft_coverage_schema(stage=stage),
                    "declarations": {"type": "object"},
                    "factual_events": {"type": "array"},
                },
            }
        },
        "stage": stage,
        "coverage_contract_version": COVERAGE_CONTRACT_VERSION,
    }


def coverage_repair_output_schema(stage: Literal["skeleton", "rendering"]) -> dict[str, Any]:
    return {
        "type": "object",
        "required": ["draft_coverage"],
        "additionalProperties": False,
        "properties": {"draft_coverage": draft_coverage_schema(stage=stage)},
        "stage": f"generator_{stage}_coverage_repair",
        "coverage_contract_version": COVERAGE_CONTRACT_VERSION,
    }


@dataclass(frozen=True)
class CoverageIssue:
    code: str
    path: str
    message: str
    retryable: bool = True
    plan_node_ids: tuple[str, ...] = ()
    source_ids: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "path": self.path,
            "message": self.message,
            "retryable": self.retryable,
            "plan_node_ids": list(self.plan_node_ids),
            "source_ids": list(self.source_ids),
        }


@dataclass(frozen=True)
class CanonicalizationResult:
    coverage: dict[str, Any]
    changes: tuple[dict[str, Any], ...]
    issues: tuple[CoverageIssue, ...]

    @property
    def valid_shape(self) -> bool:
        return not self.issues

    def as_dict(self) -> dict[str, Any]:
        return {
            "contract_version": COVERAGE_CONTRACT_VERSION,
            "coverage": copy.deepcopy(self.coverage),
            "changes": copy.deepcopy(list(self.changes)),
            "issues": [issue.as_dict() for issue in self.issues],
            "idempotent_target": True,
        }


def _identity_values(
    *,
    task_identity: Mapping[str, Any] | None,
    generation_plan_id: str | None,
    generation_plan_sha256: str | None,
    draft_text: str,
    stage: str,
) -> dict[str, Any]:
    identity = task_identity or {}
    return {
        "contract_version": COVERAGE_CONTRACT_VERSION,
        "task_id": identity.get("task_id"),
        "story_id": identity.get("story_id"),
        "timeline_id": identity.get("timeline_id"),
        "stage": stage,
        "generation_plan_id": generation_plan_id,
        "generation_plan_sha256": generation_plan_sha256,
        "draft_hash": stable_json_hash(draft_text),
    }


def canonicalize_draft_coverage(
    raw_coverage: Any,
    *,
    generation_plan: Mapping[str, Any],
    draft_text: str,
    stage: Literal["skeleton", "rendering"],
    task_identity: Mapping[str, Any] | None = None,
    generation_plan_id: str | None = None,
    generation_plan_sha256: str | None = None,
    inherited_from_skeleton: str | None = None,
) -> CanonicalizationResult:
    changes: list[dict[str, Any]] = []
    issues: list[CoverageIssue] = []
    value = copy.deepcopy(raw_coverage)
    if isinstance(value, Mapping) and set(value) == {"draft_coverage"}:
        value = copy.deepcopy(value["draft_coverage"])
        changes.append({"path": "$", "operation": "unwrap", "alias": "draft_coverage"})
    elif isinstance(value, Mapping) and set(value) == {"coverage"}:
        value = copy.deepcopy(value["coverage"])
        changes.append({"path": "$", "operation": "root_alias", "from": "coverage", "to": "draft_coverage"})
    if isinstance(value, list):
        # A naked list has no identity/hash boundary.  Preserve it verbatim as
        # evidence, but never guess that it is the canonical nodes collection.
        value = {"legacy_list": copy.deepcopy(value)}
        issues.append(CoverageIssue(
            "GENERATOR_COVERAGE_NODES_MISSING",
            "draft_coverage.nodes",
            "naked coverage list cannot be promoted to draft_coverage.nodes without repair",
        ))
    elif not isinstance(value, Mapping):
        value = {"raw_value": copy.deepcopy(value)}
        issues.append(CoverageIssue("GENERATOR_COVERAGE_MISSING", "draft_coverage", "draft_coverage must be a mapping"))
    coverage = copy.deepcopy(dict(value))
    for alias, canonical in ROOT_ALIASES.items():
        if alias in coverage and canonical not in coverage:
            coverage[canonical] = coverage.pop(alias)
            changes.append({"path": f"draft_coverage.{alias}", "operation": "alias", "to": canonical})
    identity_values = _identity_values(
        task_identity=task_identity,
        generation_plan_id=generation_plan_id,
        generation_plan_sha256=generation_plan_sha256,
        draft_text=draft_text,
        stage=stage,
    )
    for key, expected in identity_values.items():
        if key not in coverage:
            coverage[key] = expected
            changes.append({"path": f"draft_coverage.{key}", "operation": "inject_verified_identity"})
    nodes = coverage.get("nodes")
    if isinstance(nodes, list):
        plan_by_id = {
            str(plan.get("node_id")): plan
            for plan in flatten_plan_nodes(generation_plan)
            if plan.get("node_id")
        }
        canonical_nodes: list[Any] = []
        for index, raw_node in enumerate(nodes):
            if not isinstance(raw_node, Mapping):
                canonical_nodes.append(copy.deepcopy(raw_node))
                continue
            node = copy.deepcopy(dict(raw_node))
            for alias, canonical in NODE_ALIASES.items():
                if alias in node and canonical not in node:
                    raw_value = node.pop(alias)
                    if canonical == "outline_node_ids" and not isinstance(raw_value, list):
                        raw_value = [raw_value]
                    if canonical == "output_spans" and not isinstance(raw_value, list):
                        raw_value = [raw_value]
                    node[canonical] = raw_value
                    changes.append({"path": f"draft_coverage.nodes[{index}].{alias}", "operation": "alias", "to": canonical})
            if isinstance(node.get("output_spans"), Mapping):
                node["output_spans"] = [copy.deepcopy(dict(node["output_spans"]))]
                changes.append({"path": f"draft_coverage.nodes[{index}].output_spans", "operation": "single_to_list"})
            for key in ("output_spans", "deviations"):
                if node.get(key) is None:
                    node[key] = []
                    changes.append({"path": f"draft_coverage.nodes[{index}].{key}", "operation": "normalize_empty_list"})
            plan = plan_by_id.get(str(node.get("plan_node_id", "")))
            if plan is not None and "merge_with" in node:
                expected_merge = plan.get("merge_with")
                actual_merge = node.get("merge_with")
                equivalent = merge_targets(actual_merge) == merge_targets(expected_merge)
                if equivalent and actual_merge != expected_merge:
                    node["merge_with"] = copy.deepcopy(expected_merge)
                    changes.append({
                        "path": f"draft_coverage.nodes[{index}].merge_with",
                        "operation": "restore_verified_plan_shape",
                    })
            canonical_nodes.append(node)
        coverage["nodes"] = canonical_nodes
        coverage["node_count"] = len(canonical_nodes)
    elif "node_count" not in coverage:
        coverage["node_count"] = 0
    if stage == "rendering" and "inherited_from_skeleton" not in coverage:
        coverage["inherited_from_skeleton"] = inherited_from_skeleton
        changes.append({"path": "draft_coverage.inherited_from_skeleton", "operation": "inject_verified_identity"})
    return CanonicalizationResult(coverage, tuple(changes), tuple(issues))


def _node_source_ids(node: Mapping[str, Any] | None) -> tuple[str, ...]:
    if not node:
        return ()
    value = node.get("source_event_id")
    return (str(value),) if value not in (None, "") else ()


def validate_draft_coverage(
    coverage: Mapping[str, Any],
    *,
    generator_input: Mapping[str, Any],
    draft_text: str,
    stage: Literal["skeleton", "rendering"],
    skeleton_coverage: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    issues: list[CoverageIssue] = []
    plan_nodes = flatten_plan_nodes(generator_input.get("generation_plan", {}))
    plan_by_id = {str(node.get("node_id")): node for node in plan_nodes if node.get("node_id")}
    expected_ids = [str(node.get("node_id")) for node in plan_nodes]
    metadata = generator_input.get("metadata", {})
    provenance = generator_input.get("provenance", {})
    evidence = generator_input.get("validation_evidence", {})
    expected_root = {
        "contract_version": COVERAGE_CONTRACT_VERSION,
        "task_id": metadata.get("task_id"),
        "story_id": metadata.get("story_id"),
        "timeline_id": metadata.get("timeline_id"),
        "stage": stage,
        "generation_plan_id": provenance.get("generation_plan_id"),
        "generation_plan_sha256": evidence.get("generation_plan_sha256"),
        "draft_hash": stable_json_hash(draft_text),
    }
    unknown_root = sorted(set(coverage) - set(ROOT_REQUIRED_FIELDS) - set(ROOT_OPTIONAL_FIELDS))
    for key in unknown_root:
        issues.append(CoverageIssue("GENERATOR_COVERAGE_CANONICALIZATION_FAILED", f"draft_coverage.{key}", "unknown root field is not silently removed"))
    for key in ROOT_REQUIRED_FIELDS:
        if key not in coverage:
            issues.append(CoverageIssue("GENERATOR_COVERAGE_NODES_MISSING" if key == "nodes" else "GENERATOR_COVERAGE_MISSING", f"draft_coverage.{key}", "required coverage field is missing"))
    for key, expected in expected_root.items():
        if coverage.get(key) != expected:
            code = "GENERATOR_COVERAGE_DRAFT_HASH_MISMATCH" if key == "draft_hash" else "GENERATOR_COVERAGE_PLAN_MISMATCH" if key.startswith("generation_plan") else "GENERATOR_COVERAGE_CANONICALIZATION_FAILED"
            issues.append(CoverageIssue(code, f"draft_coverage.{key}", "coverage identity does not match the validated runtime", retryable=True))
    nodes = coverage.get("nodes")
    if not isinstance(nodes, list):
        issues.append(CoverageIssue("GENERATOR_COVERAGE_NODES_MISSING", "draft_coverage.nodes", "nodes must be an ordered list"))
        nodes = []
    if coverage.get("node_count") != len(nodes):
        issues.append(CoverageIssue("GENERATOR_COVERAGE_PLAN_MISMATCH", "draft_coverage.node_count", "node_count does not match nodes"))
    actual_ids = [str(row.get("plan_node_id")) for row in nodes if isinstance(row, Mapping)]
    duplicates = sorted({node_id for node_id in actual_ids if actual_ids.count(node_id) > 1})
    for node_id in duplicates:
        plan = plan_by_id.get(node_id)
        issues.append(CoverageIssue("GENERATOR_COVERAGE_DUPLICATE_NODE", "draft_coverage.nodes", "plan node appears more than once", plan_node_ids=(node_id,), source_ids=_node_source_ids(plan)))
    for node_id in sorted(set(actual_ids) - set(expected_ids)):
        issues.append(CoverageIssue("GENERATOR_COVERAGE_UNKNOWN_NODE", "draft_coverage.nodes", "coverage contains an unknown plan node", plan_node_ids=(node_id,)))
    for node_id in [value for value in expected_ids if value not in actual_ids]:
        plan = plan_by_id[node_id]
        issues.append(CoverageIssue("GENERATOR_COVERAGE_REQUIRED_NODE_MISSING", "draft_coverage.nodes", "required plan node has no coverage disposition", plan_node_ids=(node_id,), source_ids=_node_source_ids(plan)))
    if actual_ids != expected_ids:
        issues.append(CoverageIssue("GENERATOR_COVERAGE_PLAN_MISMATCH", "draft_coverage.nodes", "coverage node order differs from generation_plan", plan_node_ids=tuple(actual_ids)))
    normalized_spans: dict[str, tuple[tuple[int, int], ...]] = {}
    whole_draft_groups: list[str] = []
    for index, raw_row in enumerate(nodes):
        path = f"draft_coverage.nodes[{index}]"
        if not isinstance(raw_row, Mapping):
            issues.append(CoverageIssue("GENERATOR_COVERAGE_PARSE_FAILED", path, "coverage row must be a mapping"))
            continue
        row = dict(raw_row)
        node_id = str(row.get("plan_node_id", ""))
        plan = plan_by_id.get(node_id)
        unknown = sorted(set(row) - set(NODE_REQUIRED_FIELDS))
        for key in unknown:
            issues.append(CoverageIssue("GENERATOR_COVERAGE_CANONICALIZATION_FAILED", f"{path}.{key}", "unknown node field is not silently removed", plan_node_ids=(node_id,) if node_id else ()))
        for key in NODE_REQUIRED_FIELDS:
            if key not in row:
                issues.append(CoverageIssue("GENERATOR_COVERAGE_MISSING", f"{path}.{key}", "required node field is missing", plan_node_ids=(node_id,) if node_id else (), source_ids=_node_source_ids(plan)))
        if plan is None:
            continue
        expected_outline = [str(plan.get("source_event_id"))]
        expected_values = {
            "outline_node_ids": expected_outline,
            "importance": plan.get("importance"),
            "treatment": plan.get("treatment"),
            "merge_with": plan.get("merge_with"),
            "authorization": expected_authorization(plan),
            "budget": expected_budget(generator_input, plan),
        }
        for key, expected in expected_values.items():
            if row.get(key) != expected:
                issues.append(CoverageIssue("GENERATOR_COVERAGE_PLAN_MISMATCH", f"{path}.{key}", f"{key} differs from generation_plan", plan_node_ids=(node_id,), source_ids=_node_source_ids(plan)))
        if not isinstance(row.get("deviations"), list):
            issues.append(CoverageIssue("GENERATOR_COVERAGE_PARSE_FAILED", f"{path}.deviations", "deviations must be a list", plan_node_ids=(node_id,)))
        if not isinstance(row.get("source_trace"), list) or not row.get("source_trace"):
            issues.append(CoverageIssue("GENERATOR_COVERAGE_PARSE_FAILED", f"{path}.source_trace", "source_trace must be a non-empty list", plan_node_ids=(node_id,), source_ids=_node_source_ids(plan)))
        spans = row.get("output_spans")
        parsed_spans: list[tuple[int, int]] = []
        if not isinstance(spans, list):
            issues.append(CoverageIssue("GENERATOR_COVERAGE_INVALID_SPAN", f"{path}.output_spans", "output_spans must be a list", plan_node_ids=(node_id,)))
            spans = []
        for span_index, span in enumerate(spans):
            span_path = f"{path}.output_spans[{span_index}]"
            if not isinstance(span, Mapping) or not isinstance(span.get("start"), int) or not isinstance(span.get("end"), int):
                issues.append(CoverageIssue("GENERATOR_COVERAGE_INVALID_SPAN", span_path, "span requires integer start/end", plan_node_ids=(node_id,)))
                continue
            start, end = int(span["start"]), int(span["end"])
            if start < 0 or end <= start or end > len(draft_text):
                issues.append(CoverageIssue("GENERATOR_COVERAGE_INVALID_SPAN", span_path, f"span is outside draft bounds: {start}:{end}", plan_node_ids=(node_id,)))
                continue
            if not draft_text[start:end].strip():
                issues.append(CoverageIssue("GENERATOR_COVERAGE_INVALID_SPAN", span_path, "span points only to whitespace", plan_node_ids=(node_id,)))
                continue
            parsed_spans.append((start, end))
        ordered = sorted(parsed_spans)
        if any(left[1] > right[0] for left, right in zip(ordered, ordered[1:])):
            issues.append(CoverageIssue("GENERATOR_COVERAGE_INVALID_SPAN", f"{path}.output_spans", "spans overlap within one node", plan_node_ids=(node_id,)))
        size = sum(end - start for start, end in parsed_spans)
        if row.get("actual_size") != size:
            issues.append(CoverageIssue("GENERATOR_COVERAGE_INVALID_SPAN", f"{path}.actual_size", "actual_size does not equal span size", plan_node_ids=(node_id,)))
        normalized_spans[node_id] = tuple(parsed_spans)
        importance = str(plan.get("importance"))
        treatment = str(plan.get("treatment"))
        status = str(row.get("status"))
        if importance == "C":
            if status not in {"omitted", "forbidden"} or parsed_spans or size:
                issues.append(CoverageIssue("GENERATOR_COVERAGE_C_NODE_RETURNED", f"{path}.status", "C node may not return prose spans", retryable=False, plan_node_ids=(node_id,), source_ids=_node_source_ids(plan)))
        else:
            expected_status = "merged" if treatment == "merge" else "compressed" if treatment == "compress" else "covered"
            if status == "missing_in_draft":
                issues.append(CoverageIssue("GENERATOR_COVERAGE_REQUIRED_NODE_MISSING", f"{path}.status", "required node is not present in the immutable draft", retryable=False, plan_node_ids=(node_id,), source_ids=_node_source_ids(plan)))
            elif status != expected_status or not parsed_spans:
                issues.append(CoverageIssue("GENERATOR_COVERAGE_REQUIRED_NODE_MISSING", f"{path}.status", "node disposition/status is incomplete", plan_node_ids=(node_id,), source_ids=_node_source_ids(plan)))
        if parsed_spans == [(0, len(draft_text))] and importance != "C":
            whole_draft_groups.append(_merge_component_key(plan_by_id, node_id))
    for node_id, plan in plan_by_id.items():
        if plan.get("treatment") == "merge":
            targets = merge_targets(plan.get("merge_with"))
            mismatched = tuple(
                target for target in targets
                if normalized_spans.get(node_id) != normalized_spans.get(target)
            )
            if not targets or mismatched:
                issues.append(CoverageIssue(
                    "GENERATOR_COVERAGE_PLAN_MISMATCH",
                    "draft_coverage.nodes",
                    "merged node does not share its target span",
                    plan_node_ids=(node_id, *(mismatched or targets)),
                    source_ids=_node_source_ids(plan),
                ))
    if len(set(whole_draft_groups)) > 1:
        issues.append(CoverageIssue("GENERATOR_COVERAGE_SEMANTIC_DRIFT", "draft_coverage.nodes[*].output_spans", "multiple unrelated nodes map to the entire draft", retryable=False, plan_node_ids=tuple(expected_ids)))
    if stage == "rendering":
        expected_inherited = stable_json_hash(skeleton_coverage) if skeleton_coverage is not None else None
        if coverage.get("inherited_from_skeleton") != expected_inherited:
            issues.append(CoverageIssue("GENERATOR_COVERAGE_PLAN_MISMATCH", "draft_coverage.inherited_from_skeleton", "rendering coverage is not bound to validated skeleton coverage"))
        before_rows = {str(row.get("plan_node_id")): row for row in (skeleton_coverage or {}).get("nodes", []) if isinstance(row, Mapping)}
        invariant_fields = ("plan_node_id", "outline_node_ids", "importance", "treatment", "merge_with", "authorization", "status")
        for row in nodes:
            if not isinstance(row, Mapping):
                continue
            node_id = str(row.get("plan_node_id"))
            before = before_rows.get(node_id)
            if before is not None and any(before.get(key) != row.get(key) for key in invariant_fields):
                issues.append(CoverageIssue("GENERATOR_COVERAGE_SEMANTIC_DRIFT", "draft_coverage.nodes", "rendering changed skeleton coverage identity/disposition", retryable=False, plan_node_ids=(node_id,)))
    return {
        "valid": not issues,
        "contract_version": COVERAGE_CONTRACT_VERSION,
        "stage": stage,
        "node_count": len(nodes),
        "expected_node_count": len(expected_ids),
        "issues": [issue.as_dict() for issue in issues],
        "coverage_check_mode": {
            "structural": "passed" if not issues else "failed",
            "semantic": "deferred_to_generator_semantic_validation_and_audit",
        },
    }


def coverage_contract_payload(
    generator_input: Mapping[str, Any],
    *,
    stage: Literal["skeleton", "rendering"] | None = None,
    skeleton_coverage: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    nodes = flatten_plan_nodes(generator_input.get("generation_plan", {}))
    skeleton_rows = {
        str(row.get("plan_node_id")): row
        for row in (skeleton_coverage or {}).get("nodes", [])
        if isinstance(row, Mapping)
    }
    plan_rows: list[dict[str, Any]] = []
    for node in nodes:
        budget = expected_budget(generator_input, node)
        row = {
            "plan_node_id": node.get("node_id"),
            "outline_node_ids": [str(node.get("source_event_id"))],
            "importance": node.get("importance"),
            "treatment": node.get("treatment"),
            "merge_with": node.get("merge_with"),
            "authorization": expected_authorization(node),
            "budget": budget,
        }
        # The stored generator_input contract is stage-neutral and remains
        # byte/semantic compatible with already validated Skeleton artifacts.
        # Stage-specific enforcement is added only to the real Prompt contract.
        if stage == "skeleton":
            row["planned_budget_contract"] = compute_planned_node_budget(
                importance=node.get("importance"),
                treatment=node.get("treatment"),
                planned_chars=int(budget["planned_chars"]),
                effective_max_chars=int(budget["effective_max_chars"]),
            )
        elif stage == "rendering":
            node_id = str(node.get("node_id"))
            skeleton_row = skeleton_rows.get(node_id)
            row["rendering_budget_contract"] = compute_rendering_node_budget(
                importance=node.get("importance"),
                treatment=node.get("treatment"),
                planned_chars=int(budget["planned_chars"]),
                effective_max_chars=int(budget["effective_max_chars"]),
                skeleton_actual_size=(
                    int(skeleton_row.get("actual_size", 0) or 0)
                    if skeleton_row is not None
                    else None
                ),
                authorization=expected_authorization(node),
            )
        plan_rows.append(row)
    payload = {
        "facts": coverage_contract_facts(),
        "schema": draft_coverage_schema(stage=stage),
        "plan_nodes": plan_rows,
    }
    if stage is not None:
        payload["expected_stage_root"] = {"stage": stage}
        if stage == "rendering":
            payload["expected_stage_root"]["inherited_from_skeleton"] = (
                stable_json_hash(skeleton_coverage) if skeleton_coverage is not None else None
            )
    return payload


def render_coverage_prompt_contract(
    stage: str,
    payload: Mapping[str, Any],
) -> str:
    generator_input = payload.get("generator_input", {}) if isinstance(payload.get("generator_input"), Mapping) else {}
    if not generator_input and isinstance(payload.get("coverage_repair_input"), Mapping):
        contract = payload["coverage_repair_input"].get("authoritative_coverage_contract", {})
        return "AUTHORITATIVE GENERATOR COVERAGE CONTRACT:\n" + yaml.safe_dump(contract, allow_unicode=True, sort_keys=False, width=140)
    protocol_stage = "skeleton" if stage == "generator_skeleton" else "rendering"
    metadata = generator_input.get("metadata", {})
    provenance = generator_input.get("provenance", {})
    based_on = None
    if protocol_stage == "rendering" and isinstance(payload.get("validated_skeleton"), Mapping):
        based_on = stable_json_hash(payload["validated_skeleton"].get("content", ""))
    expected_metadata = {
        "task_id": metadata.get("task_id"),
        "stage": "skeleton" if protocol_stage == "skeleton" else "rendered",
        "status": "runtime",
        "story_id": metadata.get("story_id"),
        "timeline_id": metadata.get("timeline_id"),
        "volume": metadata.get("volume"),
        "chapter": metadata.get("chapter"),
        "scene": metadata.get("scene"),
        "execution_contract_id": provenance.get("execution_contract_id"),
        "generation_plan_id": provenance.get("generation_plan_id"),
        "based_on_skeleton": based_on,
        "generator_modules": [row.get("document_id") for row in provenance.get("module_versions", []) if isinstance(row, Mapping)],
        "style_modules": copy.deepcopy(provenance.get("style_module_ids", [])),
        "generated_at": "required ISO-8601 timestamp",
    }
    required_must = [
        str(row.get("constraint_id")) for row in generator_input.get("execution_contract", {}).get("must_happen", [])
        if isinstance(row, Mapping) and row.get("constraint_id")
    ]
    facts = [
        {"plan_node_id": str(node.get("node_id")), "event": node.get("event")}
        for node in flatten_plan_nodes(generator_input.get("generation_plan", {})) if node.get("importance") != "C"
    ]
    skeleton_coverage = None
    if protocol_stage == "rendering" and isinstance(payload.get("validated_skeleton"), Mapping):
        candidate = payload["validated_skeleton"].get("draft_coverage")
        if isinstance(candidate, Mapping):
            skeleton_coverage = candidate
    contract = {
        "draft_metadata_exact_values": expected_metadata,
        "draft_coverage_contract": coverage_contract_payload(
            generator_input,
            stage=protocol_stage,
            skeleton_coverage=skeleton_coverage,
        ),
        "declarations_exact_shape": {
            "must_happen_ids": required_must,
            "forbidden_reveals_absent": True,
            "introduced_settings": [],
            "relationship_changes": [],
            "introduced_symbols": [],
            "introduced_memories": [],
            "workflow_exposed": False,
        },
        "factual_events_exact_rows": facts,
        "self_check": [
            "return draft and draft_coverage together",
            "draft_coverage.nodes is present and ordered exactly like plan_nodes",
            "use only canonical fields and enums",
            "compute zero-based end-exclusive Python character spans after finalizing content",
            "compute actual_size from spans and draft_hash from the exact content",
            "C nodes have no spans; merged nodes share spans with merge_with",
            "for each merge/compress node, actual_size must be <= that node's listed budget.effective_max_chars",
        ],
    }
    if protocol_stage == "skeleton":
        contract["self_check"].append(
            "for each node with non-null planned_budget_contract.planned_effective_max_chars, actual_size must not exceed that exact integer cap"
        )
    else:
        contract["self_check"].extend([
            "for each node with non-null rendering_budget_contract.rendering_effective_max_chars, actual_size must not exceed that exact integer cap",
            "never recalculate a growth limit; use the listed rendering_effective_max_chars produced by the authoritative contract",
        ])
    return "AUTHORITATIVE GENERATOR OUTPUT CONTRACT (do not invent aliases or enums):\n" + yaml.safe_dump(contract, allow_unicode=True, sort_keys=False, width=140)


def build_coverage_repair_input(
    *,
    generator_input: Mapping[str, Any],
    stage_output: Mapping[str, Any],
    original_coverage: Any,
    canonicalization: CanonicalizationResult,
    validation_errors: Sequence[Mapping[str, Any]],
    stage: Literal["skeleton", "rendering"],
    skeleton_coverage: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    content = str(stage_output.get("content", ""))
    return {
        "stage": f"generator_{stage}_coverage_repair",
        "attempt": 2,
        "immutable_draft": {"hash": stable_json_hash(content), "content": content},
        "generation_plan": copy.deepcopy(generator_input.get("generation_plan", {})),
        "generation_plan_id": generator_input.get("provenance", {}).get("generation_plan_id"),
        "generation_plan_sha256": generator_input.get("validation_evidence", {}).get("generation_plan_sha256"),
        "original_coverage": copy.deepcopy(original_coverage),
        "canonicalized_coverage": copy.deepcopy(canonicalization.coverage),
        "validation_errors": copy.deepcopy(list(validation_errors)),
        "authoritative_coverage_contract": coverage_contract_payload(
            generator_input,
            stage=stage,
            skeleton_coverage=skeleton_coverage,
        ),
        "skeleton_coverage": copy.deepcopy(skeleton_coverage),
        "constraints": [
            "return exactly one draft_coverage object and no prose",
            "do not modify, rewrite, add to, or delete from immutable_draft",
            "do not redo Judgment or change generation_plan",
            "do not change importance, treatment, merge_with, compression, authorization, or node order",
            "for each merge/compress node, actual_size must be <= authoritative_coverage_contract.plan_nodes[].budget.effective_max_chars",
            "map only text already present in immutable_draft",
            "never map every unrelated node to the whole draft",
            "if a required node is absent from the draft, set that node status to missing_in_draft with no span",
        ],
    }


def coverage_repair_invariants(
    *,
    original_stage_output: Mapping[str, Any],
    repaired_stage_output: Mapping[str, Any],
    generation_plan_before: Mapping[str, Any],
    generation_plan_after: Mapping[str, Any],
) -> dict[str, Any]:
    before_nodes = flatten_plan_nodes(generation_plan_before)
    after_nodes = flatten_plan_nodes(generation_plan_after)
    fields = ("node_id", "importance", "treatment", "merge_with", "relative_weight", "information_release")
    before_projection = [{key: node.get(key) for key in fields} for node in before_nodes]
    after_projection = [{key: node.get(key) for key in fields} for node in after_nodes]
    content_before = str(original_stage_output.get("content", ""))
    content_after = str(repaired_stage_output.get("content", ""))
    forbidden_before = original_stage_output.get("declarations", {}).get("forbidden_reveals_absent")
    forbidden_after = repaired_stage_output.get("declarations", {}).get("forbidden_reveals_absent")
    values = {
        "draft_hash_changed": stable_json_hash(content_before) != stable_json_hash(content_after),
        "generation_plan_changed": generation_plan_before != generation_plan_after,
        "node_order_changed": [node.get("node_id") for node in before_nodes] != [node.get("node_id") for node in after_nodes],
        "importance_changed": [node.get("importance") for node in before_nodes] != [node.get("importance") for node in after_nodes],
        "treatment_changed": [node.get("treatment") for node in before_nodes] != [node.get("treatment") for node in after_nodes],
        "merge_mapping_changed": [node.get("merge_with") for node in before_nodes] != [node.get("merge_with") for node in after_nodes],
        "compression_mapping_changed": [node.get("treatment") == "compress" for node in before_nodes] != [node.get("treatment") == "compress" for node in after_nodes],
        "node7_information_release_changed": (before_nodes[6].get("information_release") if len(before_nodes) > 6 else None) != (after_nodes[6].get("information_release") if len(after_nodes) > 6 else None),
        "node8_priority_changed": (before_nodes[7].get("importance") if len(before_nodes) > 7 else None) != (after_nodes[7].get("importance") if len(after_nodes) > 7 else None),
        "forbidden_reveals_changed": forbidden_before != forbidden_after,
        "non_coverage_stage_fields_changed": any(
            original_stage_output.get(key) != repaired_stage_output.get(key)
            for key in ("draft_metadata", "content", "declarations", "factual_events")
        ),
        "plan_projection_changed": before_projection != after_projection,
    }
    return {"valid": not any(values.values()), **values}
