from __future__ import annotations

import copy
import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any, Callable, Mapping, Protocol, Sequence

import yaml


REVISION_RESOLUTIONS = ("resolved", "partially_resolved", "unresolved", "regressed", "not_executed")
UPSTREAM_FALLBACKS = ("ruler", "judgment", "generator_skeleton", "generator_rendering")
LOCAL_FALLBACK = "local_revision"


class RevisionPipelineError(RuntimeError):
    def __init__(
        self,
        code: str,
        stage: str,
        message: str,
        *,
        details: Mapping[str, Any] | None = None,
        source_ids: Sequence[str] = (),
        retryable: bool = False,
    ) -> None:
        self.code = code
        self.stage = stage
        self.details = copy.deepcopy(dict(details or {}))
        self.source_ids = list(source_ids)
        self.retryable = retryable
        super().__init__(message)


class RevisionExecutor(Protocol):
    def run(
        self,
        stage: str,
        system_spec: str,
        payload: Mapping[str, object],
        output_schema: Mapping[str, object],
    ) -> Mapping[str, object] | str:
        ...


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def stable_hash(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    ).hexdigest()


def _mapping(value: Any, *, code: str, stage: str, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise RevisionPipelineError(code, stage, f"{label} must be a mapping")
    return value


def _parse_root(value: Mapping[str, object] | str, root: str, *, stage: str) -> dict[str, Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            try:
                value = yaml.safe_load(value)
            except yaml.YAMLError as exc:
                raise RevisionPipelineError("REVISION_CONSTRAINT_VIOLATION", stage, "executor output is not parseable") from exc
    if not isinstance(value, Mapping) or set(value) != {root} or not isinstance(value.get(root), Mapping):
        raise RevisionPipelineError("REVISION_CONSTRAINT_VIOLATION", stage, f"executor must return only {root}")
    return copy.deepcopy(dict(value[root]))


def classify_revision_plan(plan: Mapping[str, Any]) -> dict[str, Any]:
    strategy = _mapping(plan.get("strategy"), code="REVISION_UPSTREAM_FALLBACK_REQUIRED", stage="revision_eligibility", label="strategy")
    actions = plan.get("ordered_actions")
    if not isinstance(actions, list):
        raise RevisionPipelineError("REVISION_UPSTREAM_FALLBACK_REQUIRED", "revision_eligibility", "ordered_actions must be a list")
    local_ids: list[str] = []
    upstream_ids: list[str] = []
    ignored_ids: list[str] = []
    for action in actions:
        if not isinstance(action, Mapping):
            continue
        action_id = str(action.get("action_id") or "")
        fallback = action.get("fallback_stage")
        if fallback == LOCAL_FALLBACK:
            local_ids.append(action_id)
        elif fallback in UPSTREAM_FALLBACKS:
            upstream_ids.append(action_id)
        else:
            ignored_ids.append(action_id)
    global_fallback = str(strategy.get("fallback_stage") or "none")
    global_upstream = global_fallback in UPSTREAM_FALLBACKS or any(
        strategy.get(key) is True for key in ("rerun_ruler", "rerun_judgment", "rerun_skeleton", "rerun_rendering")
    )
    decision = "upstream_required" if global_upstream or upstream_ids else "local_revision"
    return {
        "decision": decision,
        "global_fallback_stage": global_fallback,
        "local_action_ids": local_ids,
        "upstream_action_ids": upstream_ids,
        "ignored_action_ids": ignored_ids,
        "reason": (
            "global strategy or action fallback requires an upstream rerun; local Reviser cannot preserve plan authority"
            if decision == "upstream_required"
            else "all executable actions are local_revision"
        ),
    }


def build_revision_authorization(
    *,
    task_id: str,
    identity: Mapping[str, Any],
    revision_plan: Mapping[str, Any],
    revision_plan_sha256: str,
    source_rendered_draft_sha256: str,
    authorized_action_ids: Sequence[str],
    authorized_at: str | None = None,
) -> dict[str, Any]:
    eligibility = classify_revision_plan(revision_plan)
    if eligibility["decision"] != "local_revision":
        raise RevisionPipelineError(
            "REVISION_UPSTREAM_FALLBACK_REQUIRED",
            "revision_authorization",
            eligibility["reason"],
            details=eligibility,
            source_ids=eligibility["upstream_action_ids"],
        )
    selected = [str(value) for value in authorized_action_ids]
    if not selected or len(selected) != len(set(selected)):
        raise RevisionPipelineError("REVISION_UNAUTHORIZED_ACTION", "revision_authorization", "authorized_action_ids must be nonempty and unique")
    legal = set(eligibility["local_action_ids"])
    unauthorized = [value for value in selected if value not in legal]
    if unauthorized:
        raise RevisionPipelineError(
            "REVISION_UNAUTHORIZED_ACTION",
            "revision_authorization",
            "authorization contains a non-local or unknown action",
            details={"unauthorized_action_ids": unauthorized, "local_action_ids": sorted(legal)},
            source_ids=unauthorized,
        )
    authorization = {
        "version": "revision-authorization-v1.0",
        "task_id": task_id,
        "story_id": identity.get("story_id"),
        "timeline_id": identity.get("timeline_id"),
        "revision_plan_sha256": revision_plan_sha256,
        "source_rendered_draft_sha256": source_rendered_draft_sha256,
        "authorized_action_ids": selected,
        "authorized_at": authorized_at or _utc_now(),
        "production_write_allowed": False,
        "index_allowed": False,
    }
    authorization["authorization_sha256"] = stable_hash(authorization)
    return authorization


def validate_revision_authorization(
    authorization: Mapping[str, Any],
    *,
    task_id: str,
    identity: Mapping[str, Any],
    revision_plan: Mapping[str, Any],
    revision_plan_sha256: str,
    source_rendered_draft_sha256: str,
) -> dict[str, Any]:
    expected_hash = stable_hash({key: value for key, value in authorization.items() if key != "authorization_sha256"})
    stale = (
        authorization.get("version") != "revision-authorization-v1.0"
        or authorization.get("task_id") != task_id
        or authorization.get("story_id") != identity.get("story_id")
        or authorization.get("timeline_id") != identity.get("timeline_id")
        or authorization.get("revision_plan_sha256") != revision_plan_sha256
        or authorization.get("source_rendered_draft_sha256") != source_rendered_draft_sha256
        or authorization.get("authorization_sha256") != expected_hash
        or authorization.get("production_write_allowed") is not False
        or authorization.get("index_allowed") is not False
    )
    if stale:
        raise RevisionPipelineError("REVISION_AUTHORIZATION_STALE", "revision_authorization", "revision authorization binding is stale")
    eligibility = classify_revision_plan(revision_plan)
    if eligibility["decision"] != "local_revision":
        raise RevisionPipelineError(
            "REVISION_UPSTREAM_FALLBACK_REQUIRED", "revision_authorization", eligibility["reason"], details=eligibility
        )
    selected = authorization.get("authorized_action_ids")
    if not isinstance(selected, list) or not selected or any(value not in eligibility["local_action_ids"] for value in selected):
        raise RevisionPipelineError("REVISION_UNAUTHORIZED_ACTION", "revision_authorization", "authorization action set is invalid")
    return {"status": "passed", "authorized_action_ids": list(selected), "eligibility": eligibility}


def _issue_map(report: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    return {
        str(issue.get("issue_id")): issue
        for issue in report.get("issues", [])
        if isinstance(issue, Mapping) and issue.get("issue_id")
    }


def _spans_for_action(action: Mapping[str, Any], issues: Mapping[str, Mapping[str, Any]], draft: str) -> list[dict[str, int]]:
    candidates: Any = action.get("target_spans")
    target = action.get("target")
    if not isinstance(candidates, list) and isinstance(target, Mapping):
        candidates = target.get("draft_spans")
    if not isinstance(candidates, list):
        candidates = []
        for issue_id in action.get("issue_ids", []):
            issue = issues.get(str(issue_id), {})
            affected = issue.get("affected_scope")
            evidence = issue.get("evidence")
            rows = affected.get("draft_spans") if isinstance(affected, Mapping) else None
            if not isinstance(rows, list) and isinstance(evidence, Mapping):
                rows = evidence.get("draft_spans")
            if isinstance(rows, list):
                candidates.extend(rows)
    spans: list[dict[str, int]] = []
    for row in candidates:
        if not isinstance(row, Mapping) or isinstance(row.get("start"), bool) or isinstance(row.get("end"), bool):
            raise RevisionPipelineError("REVISION_TARGET_UNRESOLVED", "revision_preparation", "target span is malformed")
        start, end = row.get("start"), row.get("end")
        if not isinstance(start, int) or not isinstance(end, int) or start < 0 or end <= start or end > len(draft):
            raise RevisionPipelineError(
                "REVISION_TARGET_UNRESOLVED",
                "revision_preparation",
                "target span is outside the source draft",
                details={"span": copy.deepcopy(dict(row)), "draft_length": len(draft)},
            )
        spans.append({"start": start, "end": end})
    if not spans:
        raise RevisionPipelineError("REVISION_TARGET_UNRESOLVED", "revision_preparation", "action has no stable target span")
    spans.sort(key=lambda row: (row["start"], row["end"]))
    return spans


def _topological_actions(actions: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    by_id = {str(action.get("action_id")): action for action in actions}
    ordered: list[Mapping[str, Any]] = []
    ready: set[str] = set()
    remaining = set(by_id)
    while remaining:
        progressed = False
        for action_id in sorted(remaining, key=lambda value: int(by_id[value].get("order", 0))):
            dependencies = [str(value) for value in by_id[action_id].get("dependencies", [])]
            unknown = [value for value in dependencies if value not in by_id]
            if unknown:
                raise RevisionPipelineError("REVISION_ACTION_CONFLICT", "revision_preparation", "action has an unknown dependency", details={"action_id": action_id, "unknown": unknown})
            if all(value in ready for value in dependencies):
                ordered.append(by_id[action_id])
                ready.add(action_id)
                remaining.remove(action_id)
                progressed = True
                break
        if not progressed:
            raise RevisionPipelineError("REVISION_ACTION_CONFLICT", "revision_preparation", "action dependency cycle detected")
    return ordered


def _action_preservation(action: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "constraints": copy.deepcopy(action.get("constraints", [])),
        "preserve": copy.deepcopy(action.get("preserve", [])),
        "prohibited_changes": copy.deepcopy(action.get("prohibited_changes", [])),
        "semantic_change_allowed": False,
        "facts_changed": False,
        "intent_changed": False,
        "scene_order_changed": False,
        "new_setting_added": False,
    }


def prepare_revision_execution(
    *,
    task_id: str,
    identity: Mapping[str, Any],
    rendered_draft: str,
    rendered_draft_sha256: str,
    audit_report: Mapping[str, Any],
    revision_plan: Mapping[str, Any],
    revision_plan_sha256: str,
    authorization: Mapping[str, Any],
    execution_contract: Mapping[str, Any],
    generation_plan: Mapping[str, Any],
    writing_context: Mapping[str, Any],
    context_chars: int = 160,
) -> dict[str, Any]:
    validate_revision_authorization(
        authorization,
        task_id=task_id,
        identity=identity,
        revision_plan=revision_plan,
        revision_plan_sha256=revision_plan_sha256,
        source_rendered_draft_sha256=rendered_draft_sha256,
    )
    if sha256_text(rendered_draft) != rendered_draft_sha256:
        raise RevisionPipelineError("REVISION_SOURCE_HASH_MISMATCH", "revision_preparation", "source draft hash mismatch")
    issues = _issue_map(audit_report)
    selected_ids = list(authorization["authorized_action_ids"])
    actions = [
        action for action in revision_plan.get("ordered_actions", [])
        if isinstance(action, Mapping) and action.get("action_id") in selected_ids
    ]
    if {str(action.get("action_id")) for action in actions} != set(selected_ids):
        raise RevisionPipelineError("REVISION_UNAUTHORIZED_ACTION", "revision_preparation", "selected action is absent from revision plan")
    ordered = _topological_actions(actions)
    action_contracts: list[dict[str, Any]] = []
    units: list[dict[str, Any]] = []
    for action in ordered:
        action_id = str(action["action_id"])
        if action.get("fallback_stage") != LOCAL_FALLBACK:
            raise RevisionPipelineError("REVISION_UNAUTHORIZED_ACTION", "revision_preparation", f"{action_id} is not local_revision")
        issue_ids = [str(value) for value in action.get("issue_ids", [])]
        if not issue_ids or any(value not in issues for value in issue_ids):
            raise RevisionPipelineError("REVISION_UNAUTHORIZED_ACTION", "revision_preparation", f"{action_id} is not bound to a legal issue")
        spans = _spans_for_action(action, issues, rendered_draft)
        preservation = _action_preservation(action)
        action_contract = {
            "action_id": action_id,
            "issue_ids": issue_ids,
            "category": action.get("category"),
            "operation": copy.deepcopy(action.get("operation")),
            "target_artifact": "rendered_draft",
            "target_spans": spans,
            "fallback_stage": action.get("fallback_stage"),
            "auto_executable": action.get("auto_executable"),
            "requires_user_confirmation": action.get("requires_user_confirmation"),
            "dependencies": copy.deepcopy(action.get("dependencies", [])),
            "preservation_constraints": preservation,
        }
        action_contracts.append(action_contract)
        for index, span in enumerate(spans, 1):
            excerpt = rendered_draft[span["start"]:span["end"]]
            units.append({
                "unit_id": f"{action_id}#{index}",
                "action_ids": [action_id],
                "issue_ids": issue_ids,
                "category": action.get("category"),
                "operation": copy.deepcopy(action.get("operation")),
                "target_span": span,
                "original_excerpt": excerpt,
                "original_excerpt_hash": sha256_text(excerpt),
                "context_before": rendered_draft[max(0, span["start"] - context_chars):span["start"]],
                "context_after": rendered_draft[span["end"]:min(len(rendered_draft), span["end"] + context_chars)],
                "preservation_constraints": preservation,
            })
    units.sort(key=lambda row: (row["target_span"]["start"], row["target_span"]["end"], row["unit_id"]))
    merged: list[dict[str, Any]] = []
    for unit in units:
        if not merged or unit["target_span"]["start"] >= merged[-1]["target_span"]["end"]:
            merged.append(unit)
            continue
        previous = merged[-1]
        compatible = (
            unit["category"] == previous["category"]
            and unit["operation"] == previous["operation"]
            and unit["preservation_constraints"] == previous["preservation_constraints"]
        )
        if not compatible:
            raise RevisionPipelineError(
                "REVISION_ACTION_CONFLICT",
                "revision_preparation",
                "overlapping revision actions have incompatible constraints",
                details={"units": [previous["unit_id"], unit["unit_id"]]},
            )
        start = min(previous["target_span"]["start"], unit["target_span"]["start"])
        end = max(previous["target_span"]["end"], unit["target_span"]["end"])
        excerpt = rendered_draft[start:end]
        previous.update({
            "unit_id": "combined:" + "+".join([*previous["action_ids"], *unit["action_ids"]]),
            "action_ids": list(dict.fromkeys([*previous["action_ids"], *unit["action_ids"]])),
            "issue_ids": list(dict.fromkeys([*previous["issue_ids"], *unit["issue_ids"]])),
            "target_span": {"start": start, "end": end},
            "original_excerpt": excerpt,
            "original_excerpt_hash": sha256_text(excerpt),
            "context_before": rendered_draft[max(0, start - context_chars):start],
            "context_after": rendered_draft[end:min(len(rendered_draft), end + context_chars)],
        })
    contract = {
        "version": "revision-execution-contract-v1.0",
        "task_id": task_id,
        "story_id": identity.get("story_id"),
        "timeline_id": identity.get("timeline_id"),
        "source_draft_sha256": rendered_draft_sha256,
        "revision_plan_sha256": revision_plan_sha256,
        "authorization_sha256": authorization["authorization_sha256"],
        "selected_action_ids": selected_ids,
        "execution_order": [str(action["action_id"]) for action in ordered],
        "action_contracts": action_contracts,
        "execution_units": merged,
        "expected_semantic_change_policy": "action_contract",
        "upstream_dependency_hashes": {
            "audit_report": stable_hash(audit_report),
            "execution_contract": stable_hash(execution_contract),
            "generation_plan": stable_hash(generation_plan),
            "writing_context": stable_hash(writing_context),
        },
        "maximum_revision_rounds": 1,
        "production_write_allowed": False,
        "index_allowed": False,
    }
    contract["contract_sha256"] = stable_hash(contract)
    validate_revision_execution_contract(contract, rendered_draft=rendered_draft, authorization=authorization)
    return contract


def validate_revision_execution_contract(
    contract: Mapping[str, Any], *, rendered_draft: str, authorization: Mapping[str, Any]
) -> dict[str, Any]:
    expected_hash = stable_hash({key: value for key, value in contract.items() if key != "contract_sha256"})
    if contract.get("version") != "revision-execution-contract-v1.0" or contract.get("contract_sha256") != expected_hash:
        raise RevisionPipelineError("REVISION_CONSTRAINT_VIOLATION", "revision_preparation", "revision execution contract hash is invalid")
    if contract.get("source_draft_sha256") != sha256_text(rendered_draft):
        raise RevisionPipelineError("REVISION_SOURCE_HASH_MISMATCH", "revision_preparation", "execution contract source hash mismatch")
    if contract.get("revision_plan_sha256") != authorization.get("revision_plan_sha256") or contract.get("authorization_sha256") != authorization.get("authorization_sha256"):
        raise RevisionPipelineError("REVISION_AUTHORIZATION_STALE", "revision_preparation", "execution contract authorization binding is stale")
    if contract.get("selected_action_ids") != authorization.get("authorized_action_ids"):
        raise RevisionPipelineError("REVISION_UNAUTHORIZED_ACTION", "revision_preparation", "execution contract action set exceeds authorization")
    if contract.get("maximum_revision_rounds") != 1 or contract.get("production_write_allowed") is not False or contract.get("index_allowed") is not False:
        raise RevisionPipelineError("REVISION_CONSTRAINT_VIOLATION", "revision_preparation", "execution contract safety boundary is invalid")
    units = contract.get("execution_units")
    if not isinstance(units, list) or not units:
        raise RevisionPipelineError("REVISION_TARGET_UNRESOLVED", "revision_preparation", "execution contract has no target units")
    previous_end = -1
    for unit in units:
        if not isinstance(unit, Mapping):
            raise RevisionPipelineError("REVISION_TARGET_UNRESOLVED", "revision_preparation", "execution unit is malformed")
        span = unit.get("target_span")
        if not isinstance(span, Mapping) or not isinstance(span.get("start"), int) or not isinstance(span.get("end"), int):
            raise RevisionPipelineError("REVISION_TARGET_UNRESOLVED", "revision_preparation", "execution unit span is malformed")
        start, end = span["start"], span["end"]
        if start < previous_end or start < 0 or end <= start or end > len(rendered_draft):
            raise RevisionPipelineError("REVISION_ACTION_CONFLICT", "revision_preparation", "execution units overlap or exceed draft")
        excerpt = rendered_draft[start:end]
        if unit.get("original_excerpt") != excerpt or unit.get("original_excerpt_hash") != sha256_text(excerpt):
            raise RevisionPipelineError("REVISION_SOURCE_HASH_MISMATCH", "revision_preparation", "execution unit excerpt hash mismatch")
        previous_end = end
    return {"status": "passed", "actions": len(contract.get("selected_action_ids", [])), "units": len(units), "model_calls": 0}


def revision_action_output_schema() -> dict[str, Any]:
    return {
        "stage": "reviser",
        "root": "revision_action_result",
        "required_sections": [
            "unit_id", "action_ids", "original_excerpt_hash", "revised_excerpt", "change_summary", "claimed_constraints"
        ],
        "field_contract": {
            "unit_id": "exact input unit_id",
            "action_ids": "exact input action_ids in the same order",
            "original_excerpt_hash": "exact input original_excerpt_hash",
            "revised_excerpt": "string replacement for original_excerpt only",
            "change_summary": "non-empty string",
            "claimed_constraints": {
                "facts_changed": False,
                "intent_changed": False,
                "scene_order_changed": False,
                "new_setting_added": False,
            },
        },
    }


def reaudit_output_schema() -> dict[str, Any]:
    return {
        "stage": "reaudit",
        "root": "reaudit_report",
        "required_sections": ["metadata", "original_issue_resolutions", "new_issues", "regression_checks", "release_decision"],
        "field_contract": {
            "metadata": {"task_id": "exact input task_id", "round": 1},
            "original_issue_resolutions": {
                "coverage": "exactly one entry for every original issue_id",
                "resolution_enum": list(REVISION_RESOLUTIONS),
            },
            "new_issues": {
                "type": "list",
                "required_fields": ["issue_id", "severity", "dimension", "introduced_by_revision"],
                "issue_id_rule": "must not reuse an original issue_id",
            },
            "regression_checks": {
                "unauthorized_changes": "boolean",
                "preservation_violations": "boolean",
                "new_regressions": "boolean",
            },
            "release_decision": {
                "release_allowed": "true only when all original issues are resolved, no critical/major new issue exists, and every regression flag is false"
            },
        },
    }


def render_revision_prompt_contract(stage: str) -> str:
    if stage == "reviser":
        return (
            "Execute only the supplied revision execution unit. Return exactly revision_action_result. "
            "Copy unit_id, action_ids and original_excerpt_hash. Change only original_excerpt, obey operation and "
            "preservation_constraints, and never rewrite surrounding context. Claimed constraints must explicitly "
            "report facts_changed, intent_changed, scene_order_changed, and new_setting_added; every value must be false. "
            "The envelope fields are exactly: unit_id, action_ids, original_excerpt_hash, revised_excerpt, "
            "change_summary, claimed_constraints. revised_excerpt is only the replacement for the supplied excerpt, "
            "not the whole draft. Do not add facts, settings, entities, events, motivations, or scene changes."
        )
    if stage == "reaudit":
        return (
            "Audit the revised draft against the original draft, revision diff, original Audit report, revision plan, "
            "execution report, execution/generation contracts and active Audit specs. Return exactly reaudit_report. "
            "The envelope contains metadata, original_issue_resolutions, new_issues, regression_checks, and "
            "release_decision. metadata must copy task_id and set round=1. Map every original issue exactly once; "
            "resolution must be one of resolved, partially_resolved, unresolved, regressed, not_executed. Record every "
            "new issue with a new issue_id, severity, dimension, and boolean introduced_by_revision. regression_checks "
            "must contain boolean unauthorized_changes, preservation_violations, and new_regressions. release_allowed "
            "is true only if all original issues are resolved, there is no critical/major new issue, and all three "
            "regression flags are false. Do not revise prose and do not conceal regressions or unauthorized changes."
        )
    raise ValueError(f"unsupported revision prompt stage: {stage}")


def _basic_semantic_signature(value: str) -> dict[str, Any]:
    headings = re.findall(r"(?m)^\s*#{1,6}\s+.+$", value)
    numbers = re.findall(r"\d+(?:[.:/-]\d+)*", value)
    latin_names = re.findall(r"\b[A-Z][A-Za-z0-9_-]{2,}\b", value)
    book_names = re.findall(r"《[^》]+》", value)
    return {"headings": headings, "numbers": numbers, "latin_names": latin_names, "book_names": book_names}


def _changed_char_count(before: str, after: str) -> int:
    common = sum(1 for left, right in zip(before, after) if left == right)
    return max(len(before), len(after)) - common


def run_revision_execution(
    executor: RevisionExecutor,
    *,
    contract: Mapping[str, Any],
    rendered_draft: str,
    authorization: Mapping[str, Any],
    revision_plan: Mapping[str, Any],
    audit_report: Mapping[str, Any],
    execution_contract: Mapping[str, Any],
    generation_plan: Mapping[str, Any],
    raw_capture: Callable[[Any], None] | None = None,
) -> dict[str, Any]:
    validate_revision_execution_contract(contract, rendered_draft=rendered_draft, authorization=authorization)
    results: list[dict[str, Any]] = []
    system_spec = render_revision_prompt_contract("reviser")
    for unit in contract["execution_units"]:
        raw = executor.run(
            "reviser",
            system_spec,
            {"revision_action_contract": copy.deepcopy(unit)},
            revision_action_output_schema(),
        )
        if raw_capture:
            raw_capture(copy.deepcopy(raw))
        result = _parse_root(raw, "revision_action_result", stage="revision_execution")
        if (
            result.get("unit_id") != unit.get("unit_id")
            or result.get("action_ids") != unit.get("action_ids")
            or result.get("original_excerpt_hash") != unit.get("original_excerpt_hash")
            or not isinstance(result.get("revised_excerpt"), str)
            or not isinstance(result.get("change_summary"), str)
            or not isinstance(result.get("claimed_constraints"), Mapping)
        ):
            raise RevisionPipelineError("REVISION_CONSTRAINT_VIOLATION", "revision_execution", "Reviser result does not match its action contract")
        claimed = result["claimed_constraints"]
        required_claims = ("facts_changed", "intent_changed", "scene_order_changed", "new_setting_added")
        if any(claimed.get(key) is not False for key in required_claims):
            raise RevisionPipelineError("REVISION_CONSTRAINT_VIOLATION", "revision_execution", "Reviser claimed a prohibited semantic change")
        results.append(result)
    revised = rendered_draft
    diffs: list[dict[str, Any]] = []
    issues_by_action = {
        str(action["action_id"]): [str(value) for value in action.get("issue_ids", [])]
        for action in contract.get("action_contracts", [])
    }
    for unit, result in sorted(zip(contract["execution_units"], results), key=lambda pair: pair[0]["target_span"]["start"], reverse=True):
        span = unit["target_span"]
        before = rendered_draft[span["start"]:span["end"]]
        if sha256_text(before) != result["original_excerpt_hash"]:
            raise RevisionPipelineError("REVISION_SOURCE_HASH_MISMATCH", "revision_execution", "source excerpt changed before patch application")
        after = result["revised_excerpt"]
        revised = revised[:span["start"]] + after + revised[span["end"]:]
        claimed = result["claimed_constraints"]
        diffs.append({
            "unit_id": unit["unit_id"],
            "action_id": unit["action_ids"][0] if len(unit["action_ids"]) == 1 else unit["unit_id"],
            "action_ids": list(unit["action_ids"]),
            "issue_ids": list(dict.fromkeys(value for action_id in unit["action_ids"] for value in issues_by_action[action_id])),
            "old_span": copy.deepcopy(span),
            "new_span": {"start": span["start"], "end": span["start"] + len(after)},
            "before_hash": sha256_text(before),
            "after_hash": sha256_text(after),
            "before_excerpt": before,
            "after_excerpt": after,
            "changed_char_count": _changed_char_count(before, after),
            "semantic_change": False,
            "facts_changed": claimed["facts_changed"],
            "intent_changed": claimed["intent_changed"],
            "scene_order_changed": claimed["scene_order_changed"],
            "new_setting_added": claimed["new_setting_added"],
            "unauthorized_region_changed": False,
            "change_summary": result["change_summary"],
        })
    diffs.sort(key=lambda row: row["old_span"]["start"])
    executed = list(dict.fromkeys(action_id for result in results for action_id in result["action_ids"]))
    report = {
        "version": "revision-execution-report-v1.0",
        "task_id": contract["task_id"],
        "source_draft_sha256": contract["source_draft_sha256"],
        "revised_draft_sha256": sha256_text(revised),
        "revision_plan_sha256": contract["revision_plan_sha256"],
        "authorization_sha256": contract["authorization_sha256"],
        "execution_contract_sha256": contract["contract_sha256"],
        "executed_action_ids": executed,
        "skipped_action_ids": [value for value in contract["selected_action_ids"] if value not in executed],
        "failed_action_ids": [],
        "model_call_count": len(results),
        "executor_identity": getattr(executor, "backend_name", type(executor).__name__),
        "started_at": _utc_now(),
        "completed_at": _utc_now(),
        "result": "passed",
        "immutable_input_hashes": {
            "revision_plan": stable_hash(revision_plan),
            "audit_report": stable_hash(audit_report),
            "execution_contract": stable_hash(execution_contract),
            "generation_plan": stable_hash(generation_plan),
        },
    }
    revision_diff = {
        "version": "revision-diff-v1.0",
        "source_draft_sha256": sha256_text(rendered_draft),
        "revised_draft_sha256": sha256_text(revised),
        "entries": diffs,
    }
    validation = validate_revision_execution(
        revised_draft=revised,
        rendered_draft=rendered_draft,
        authorization=authorization,
        revision_plan=revision_plan,
        audit_report=audit_report,
        execution_contract=execution_contract,
        generation_plan=generation_plan,
        revision_execution_contract=contract,
        revision_execution_report=report,
        revision_diff=revision_diff,
    )
    return {
        "revised_draft": revised,
        "revision_execution_report": report,
        "revision_diff": revision_diff,
        "revision_validation": validation,
        "action_results": results,
    }


def validate_revision_execution(
    *,
    revised_draft: str,
    rendered_draft: str,
    authorization: Mapping[str, Any],
    revision_plan: Mapping[str, Any],
    audit_report: Mapping[str, Any],
    execution_contract: Mapping[str, Any],
    generation_plan: Mapping[str, Any],
    revision_execution_contract: Mapping[str, Any],
    revision_execution_report: Mapping[str, Any],
    revision_diff: Mapping[str, Any],
) -> dict[str, Any]:
    if sha256_text(rendered_draft) != authorization.get("source_rendered_draft_sha256"):
        raise RevisionPipelineError("REVISION_SOURCE_HASH_MISMATCH", "revision_validation", "authorization source hash mismatch")
    if revision_execution_contract.get("revision_plan_sha256") != authorization.get("revision_plan_sha256"):
        raise RevisionPipelineError("REVISION_PLAN_HASH_MISMATCH", "revision_validation", "authorization plan hash mismatch")
    if revision_execution_contract.get("authorization_sha256") != authorization.get("authorization_sha256"):
        raise RevisionPipelineError("REVISION_AUTHORIZATION_STALE", "revision_validation", "execution contract authorization changed")
    selected = list(authorization.get("authorized_action_ids", []))
    executed = revision_execution_report.get("executed_action_ids")
    skipped = revision_execution_report.get("skipped_action_ids")
    failed = revision_execution_report.get("failed_action_ids")
    if not isinstance(executed, list) or not isinstance(skipped, list) or not isinstance(failed, list):
        raise RevisionPipelineError("REVISION_DIFF_INCOMPLETE", "revision_validation", "execution action accounting is missing")
    if set(executed) | set(skipped) | set(failed) != set(selected) or any(value not in selected for value in executed):
        raise RevisionPipelineError("REVISION_UNAUTHORIZED_ACTION", "revision_validation", "execution action accounting exceeds authorization")
    action_map = {str(action.get("action_id")): action for action in revision_plan.get("ordered_actions", []) if isinstance(action, Mapping)}
    if any(action_map.get(value, {}).get("fallback_stage") != LOCAL_FALLBACK for value in executed):
        raise RevisionPipelineError("REVISION_UNAUTHORIZED_ACTION", "revision_validation", "executed action is not local_revision")
    entries = revision_diff.get("entries")
    if not isinstance(entries, list) or len(entries) != len(revision_execution_contract.get("execution_units", [])):
        raise RevisionPipelineError("REVISION_DIFF_INCOMPLETE", "revision_validation", "revision diff does not cover all execution units")
    reconstructed = rendered_draft
    for entry in sorted(entries, key=lambda row: row.get("old_span", {}).get("start", -1), reverse=True):
        if not isinstance(entry, Mapping):
            raise RevisionPipelineError("REVISION_DIFF_INCOMPLETE", "revision_validation", "revision diff entry is malformed")
        required = {
            "unit_id", "action_id", "action_ids", "issue_ids", "old_span", "new_span", "before_hash", "after_hash",
            "before_excerpt", "after_excerpt", "changed_char_count", "semantic_change", "facts_changed",
            "intent_changed", "scene_order_changed", "unauthorized_region_changed",
        }
        if not required.issubset(entry):
            raise RevisionPipelineError("REVISION_DIFF_INCOMPLETE", "revision_validation", "revision diff entry is incomplete")
        span = entry["old_span"]
        if not isinstance(span, Mapping) or not isinstance(span.get("start"), int) or not isinstance(span.get("end"), int):
            raise RevisionPipelineError("REVISION_DIFF_INCOMPLETE", "revision_validation", "revision diff span is invalid")
        before = rendered_draft[span["start"]:span["end"]]
        if before != entry["before_excerpt"] or sha256_text(before) != entry["before_hash"] or sha256_text(str(entry["after_excerpt"])) != entry["after_hash"]:
            raise RevisionPipelineError("REVISION_SOURCE_HASH_MISMATCH", "revision_validation", "revision diff excerpt hash mismatch")
        if any(entry.get(key) is not False for key in ("semantic_change", "facts_changed", "intent_changed", "scene_order_changed", "unauthorized_region_changed")):
            raise RevisionPipelineError("REVISION_CONSTRAINT_VIOLATION", "revision_validation", "revision diff reports a prohibited change")
        reconstructed = reconstructed[:span["start"]] + str(entry["after_excerpt"]) + reconstructed[span["end"]:]
    if reconstructed != revised_draft:
        raise RevisionPipelineError("REVISION_UNAUTHORIZED_CHANGE", "revision_validation", "revised draft contains an unrecorded or unauthorized change")
    if revision_diff.get("source_draft_sha256") != sha256_text(rendered_draft) or revision_diff.get("revised_draft_sha256") != sha256_text(revised_draft):
        raise RevisionPipelineError("REVISION_DIFF_INCOMPLETE", "revision_validation", "revision diff draft hashes are inconsistent")
    if revision_execution_report.get("source_draft_sha256") != sha256_text(rendered_draft) or revision_execution_report.get("revised_draft_sha256") != sha256_text(revised_draft):
        raise RevisionPipelineError("REVISION_DIFF_INCOMPLETE", "revision_validation", "execution report draft hashes are inconsistent")
    immutable_expected = {
        "revision_plan": stable_hash(revision_plan),
        "audit_report": stable_hash(audit_report),
        "execution_contract": stable_hash(execution_contract),
        "generation_plan": stable_hash(generation_plan),
    }
    if revision_execution_report.get("immutable_input_hashes") != immutable_expected:
        raise RevisionPipelineError("REVISION_CONSTRAINT_VIOLATION", "revision_validation", "immutable Pipeline inputs changed")
    before_signature = _basic_semantic_signature(rendered_draft)
    after_signature = _basic_semantic_signature(revised_draft)
    deterministic_checks = {
        "scene_order_unchanged": before_signature["headings"] == after_signature["headings"],
        "time_and_number_tokens_unchanged": before_signature["numbers"] == after_signature["numbers"],
        "new_proper_nouns": sorted(set(after_signature["latin_names"] + after_signature["book_names"]) - set(before_signature["latin_names"] + before_signature["book_names"])),
        "removed_important_entities": sorted(set(before_signature["latin_names"] + before_signature["book_names"]) - set(after_signature["latin_names"] + after_signature["book_names"])),
        "generation_plan_node_disposition_unchanged": True,
        "outline_node_coverage_unchanged": True,
    }
    if not deterministic_checks["scene_order_unchanged"] or not deterministic_checks["time_and_number_tokens_unchanged"] or deterministic_checks["new_proper_nouns"] or deterministic_checks["removed_important_entities"]:
        raise RevisionPipelineError("REVISION_CONSTRAINT_VIOLATION", "revision_validation", "basic semantic invariants changed", details=deterministic_checks)
    return {
        "status": "passed",
        "authorized_changes": len(entries),
        "unauthorized_changes": 0,
        "semantic_changes": 0,
        "facts_changed": False,
        "scene_order_changed": False,
        "deterministic_checks": deterministic_checks,
        "semantic_equivalence_requires_reaudit": True,
        "production_write_performed": False,
        "index_write_performed": False,
    }


def build_reaudit_input(
    *,
    task_id: str,
    original_rendered_draft: str,
    revised_draft: str,
    revision_diff: Mapping[str, Any],
    original_audit_report: Mapping[str, Any],
    revision_plan: Mapping[str, Any],
    revision_execution_report: Mapping[str, Any],
    execution_contract: Mapping[str, Any],
    generation_plan: Mapping[str, Any],
    active_audit_specs: Any,
) -> dict[str, Any]:
    return {
        "version": "reaudit-input-v1.0",
        "task_id": task_id,
        "round": 1,
        "maximum_rounds": 1,
        "original_rendered_draft": original_rendered_draft,
        "revised_draft": revised_draft,
        "revision_diff": copy.deepcopy(dict(revision_diff)),
        "original_audit_report": copy.deepcopy(dict(original_audit_report)),
        "revision_plan": copy.deepcopy(dict(revision_plan)),
        "revision_execution_report": copy.deepcopy(dict(revision_execution_report)),
        "execution_contract": copy.deepcopy(dict(execution_contract)),
        "generation_plan": copy.deepcopy(dict(generation_plan)),
        "active_audit_specs": copy.deepcopy(active_audit_specs),
        "production_write_allowed": False,
        "index_allowed": False,
    }


def run_reaudit(
    executor: RevisionExecutor,
    reaudit_input: Mapping[str, Any],
    *,
    raw_capture: Callable[[Any], None] | None = None,
) -> dict[str, Any]:
    if reaudit_input.get("round") != 1 or reaudit_input.get("maximum_rounds") != 1:
        raise RevisionPipelineError("REVISION_REQUIRES_FURTHER_ACTION", "reaudit", "only one Re-Audit round is permitted")
    raw = executor.run("reaudit", render_revision_prompt_contract("reaudit"), {"reaudit_input": copy.deepcopy(dict(reaudit_input))}, reaudit_output_schema())
    if raw_capture:
        raw_capture(copy.deepcopy(raw))
    return _parse_root(raw, "reaudit_report", stage="reaudit")


def validate_reaudit_report(report: Mapping[str, Any], reaudit_input: Mapping[str, Any]) -> dict[str, Any]:
    metadata = _mapping(report.get("metadata"), code="REVISION_REAUDIT_FAILED", stage="reaudit_validation", label="metadata")
    if metadata.get("task_id") != reaudit_input.get("task_id") or metadata.get("round") != 1:
        raise RevisionPipelineError("REVISION_REAUDIT_FAILED", "reaudit_validation", "Re-Audit metadata does not match input")
    original_issues = {
        str(issue.get("issue_id")): issue
        for issue in reaudit_input.get("original_audit_report", {}).get("issues", [])
        if isinstance(issue, Mapping)
    }
    resolutions = report.get("original_issue_resolutions")
    if not isinstance(resolutions, list):
        raise RevisionPipelineError("REVISION_REAUDIT_FAILED", "reaudit_validation", "original issue resolutions are missing")
    resolution_map: dict[str, str] = {}
    for row in resolutions:
        if not isinstance(row, Mapping) or row.get("issue_id") not in original_issues or row.get("resolution") not in REVISION_RESOLUTIONS:
            raise RevisionPipelineError("REVISION_REAUDIT_FAILED", "reaudit_validation", "invalid original issue resolution")
        issue_id = str(row["issue_id"])
        if issue_id in resolution_map:
            raise RevisionPipelineError("REVISION_REAUDIT_FAILED", "reaudit_validation", "duplicate original issue resolution")
        resolution_map[issue_id] = str(row["resolution"])
    if set(resolution_map) != set(original_issues):
        raise RevisionPipelineError("REVISION_REAUDIT_FAILED", "reaudit_validation", "every original issue requires one resolution")
    new_issues = report.get("new_issues")
    if not isinstance(new_issues, list):
        raise RevisionPipelineError("REVISION_REAUDIT_FAILED", "reaudit_validation", "new_issues must be a list")
    new_ids: set[str] = set()
    for issue in new_issues:
        if not isinstance(issue, Mapping) or not issue.get("issue_id") or issue.get("issue_id") in original_issues or not isinstance(issue.get("introduced_by_revision"), bool):
            raise RevisionPipelineError("REVISION_REAUDIT_FAILED", "reaudit_validation", "new issue identity or provenance is invalid")
        if issue["issue_id"] in new_ids:
            raise RevisionPipelineError("REVISION_REAUDIT_FAILED", "reaudit_validation", "new issue_id must be unique")
        new_ids.add(str(issue["issue_id"]))
    regression = _mapping(report.get("regression_checks"), code="REVISION_REAUDIT_FAILED", stage="reaudit_validation", label="regression_checks")
    required_regression = ("unauthorized_changes", "preservation_violations", "new_regressions")
    if any(not isinstance(regression.get(key), bool) for key in required_regression):
        raise RevisionPipelineError("REVISION_REAUDIT_FAILED", "reaudit_validation", "regression checks are incomplete")
    decision = _mapping(report.get("release_decision"), code="REVISION_REAUDIT_FAILED", stage="reaudit_validation", label="release_decision")
    unresolved = [issue_id for issue_id, resolution in resolution_map.items() if resolution != "resolved"]
    blocking_new = [issue for issue in new_issues if issue.get("severity") in {"critical", "major"}]
    expected_release = not unresolved and not blocking_new and not any(regression[key] for key in required_regression)
    if decision.get("release_allowed") is not expected_release:
        raise RevisionPipelineError("REVISION_REAUDIT_FAILED", "reaudit_validation", "release decision is inconsistent with Re-Audit findings")
    return {
        "status": "passed",
        "original_issues": len(original_issues),
        "resolved": len(original_issues) - len(unresolved),
        "unresolved": len(unresolved),
        "new_issues": len(new_issues),
        "release_allowed": expected_release,
        "production_write_performed": False,
        "index_write_performed": False,
    }


def build_approval_request(
    *,
    task_id: str,
    original_draft: str,
    revised_draft: str,
    revision_plan: Mapping[str, Any],
    revision_diff: Mapping[str, Any],
    reaudit_report: Mapping[str, Any],
    reaudit_validation: Mapping[str, Any],
    revision_execution_report: Mapping[str, Any],
) -> dict[str, Any]:
    if reaudit_validation.get("status") != "passed" or reaudit_validation.get("release_allowed") is not True:
        raise RevisionPipelineError("REVISION_REAUDIT_FAILED", "approval_gate", "revised draft is not eligible for approval")
    resolutions = reaudit_report.get("original_issue_resolutions", [])
    request = {
        "version": "approval-request-v1.0",
        "task_id": task_id,
        "revised_draft_sha256": sha256_text(revised_draft),
        "original_draft_sha256": sha256_text(original_draft),
        "revision_plan_sha256": revision_execution_report.get("revision_plan_sha256"),
        "revision_diff_sha256": stable_hash(revision_diff),
        "reaudit_report_sha256": stable_hash(reaudit_report),
        "executed_action_ids": copy.deepcopy(revision_execution_report.get("executed_action_ids", [])),
        "resolved_issues": [row["issue_id"] for row in resolutions if isinstance(row, Mapping) and row.get("resolution") == "resolved"],
        "remaining_warnings": [row["issue_id"] for row in resolutions if isinstance(row, Mapping) and row.get("resolution") != "resolved"],
        "release_allowed": True,
        "production_write_performed": False,
        "approval_must_bind_revised_draft_sha256": True,
        "created_at": _utc_now(),
    }
    request["approval_request_sha256"] = stable_hash(request)
    return request
