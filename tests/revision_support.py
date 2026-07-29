from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Mapping

from novel_rag.runtime import ArtifactPayload, StageOutcome
from novel_rag.revision import _basic_semantic_signature, sha256_text


LOCAL_DRAFT = '第一幕\n她说："你好。"\n他点了点头。\n'
TARGET_TEXT = '"你好。"'
TARGET_START = LOCAL_DRAFT.index(TARGET_TEXT)
TARGET_END = TARGET_START + len(TARGET_TEXT)


def local_audit_report(*, fallback_stage: str = "local_revision") -> dict[str, Any]:
    return {
        "metadata": {"task_id": "revision-fixture-001", "audit_run_id": "audit-revision-fixture", "status": "runtime", "result": "pass_with_warnings", "highest_severity": "cosmetic", "created_at": "2026-07-29T00:00:00+00:00"},
        "summary": {"issue_count": 1, "blocking_count": 0, "rerun_required": fallback_stage not in {"local_revision", "none"}, "recommended_fallback_stage": fallback_stage},
        "dimension_results": [],
        "issues": [{
            "issue_id": "punctuation-rhythm",
            "dimension": "wording",
            "severity": "cosmetic",
            "code": "WORDING_PUNCTUATION",
            "affected_scope": {"draft_spans": [{"start": TARGET_START, "end": TARGET_END}]},
            "evidence": {"draft_spans": [{"start": TARGET_START, "end": TARGET_END}]},
            "fix_scope": {"operation": "replace ASCII quotation marks with Chinese quotation marks"},
            "fallback_stage": fallback_stage,
            "auto_fix_allowed": fallback_stage == "local_revision",
            "blocks_release": False,
            "dependencies": [],
        }],
        "completion": {"mandatory_checks_complete": True, "unresolved_critical": 0, "unresolved_major": 0, "release_allowed": True},
    }


def local_revision_plan(*, fallback_stage: str = "local_revision", target: bool = True) -> dict[str, Any]:
    upstream = fallback_stage in {"ruler", "judgment", "generator_skeleton", "generator_rendering"}
    action = {
        "action_id": "revision-001",
        "order": 1,
        "issue_ids": ["punctuation-rhythm"],
        "category": "wording",
        "target": {"draft_spans": [{"start": TARGET_START, "end": TARGET_END}]} if target else {},
        "operation": "replace ASCII quotation marks with Chinese quotation marks",
        "constraints": ["punctuation only"],
        "preserve": ["facts", "intent", "rhythm"],
        "prohibited_changes": ["no production write", "no new setting"],
        "validation_after": ["reaudit wording"],
        "fallback_stage": fallback_stage,
        "auto_executable": fallback_stage == "local_revision",
        "requires_user_confirmation": fallback_stage != "local_revision",
        "dependencies": [],
    }
    return {
        "metadata": {"task_id": "revision-fixture-001", "audit_run_id": "audit-revision-fixture", "status": "runtime", "based_on_report": "fixture", "created_at": "2026-07-29T00:00:00+00:00"},
        "strategy": {
            "maximum_rounds": 3,
            "current_round": 1,
            "fallback_stage": fallback_stage,
            "rerun_ruler": fallback_stage == "ruler",
            "rerun_judgment": fallback_stage in {"ruler", "judgment"},
            "rerun_skeleton": fallback_stage in {"ruler", "judgment", "generator_skeleton"},
            "rerun_rendering": upstream,
        },
        "ordered_actions": [action],
        "completion_checks": ["fixture"],
    }


class LocalRevisionPlanningDriver:
    backend_name = "local-revision-planning-fixture"
    is_test_backend = True

    def __init__(self, *, fallback_stage: str = "local_revision", target: bool = True) -> None:
        self.fallback_stage = fallback_stage
        self.target = target
        self.calls: list[str] = []

    def execute(self, stage_id: str, task: Mapping[str, Any], artifacts: Mapping[str, Mapping[str, Any]], attempt_root: Path) -> StageOutcome:
        self.calls.append(stage_id)
        common = {"status": "passed", "validator": stage_id}
        if stage_id == "ruler":
            values = {
                "planning_request": {"task_id": task["task_id"]},
                "outline_stack": {"sources": []},
                "resolved_outline_contract": {"chapter_nodes": []},
                "retrieved_context": {"documents": []},
                "ruler_input": {"task_id": task["task_id"]},
                "execution_contract": {"must_preserve": ["facts", "intent", "scene order"]},
                "execution_contract_validation": common,
                "writing_context": {"characters": ["她", "他"], "facts": ["她打招呼", "他点头"]},
                "judgment_input": {"task_id": task["task_id"]},
            }
        elif stage_id == "judgment":
            values = {
                "generation_plan": {"chapter_core": "greeting", "scenes": [{"scene_id": "scene-1", "nodes": []}], "outline_coverage": {"nodes": []}},
                "generation_plan_validation": common,
                "planning_validation": common,
            }
        elif stage_id == "generator_skeleton":
            values = {
                "generator_input": {"metadata": {"task_id": task["task_id"]}},
                "skeleton_draft": ArtifactPayload(LOCAL_DRAFT, ".md"),
                "skeleton_output": {"content": LOCAL_DRAFT},
                "draft_coverage_skeleton": {"nodes": []},
                "skeleton_validation": common,
            }
        elif stage_id == "generator_rendering":
            values = {
                "rendered_draft": ArtifactPayload(LOCAL_DRAFT, ".md"),
                "rendering_output": {"content": LOCAL_DRAFT},
                "draft_coverage_rendering": {"nodes": []},
                "rendering_validation": common,
            }
        elif stage_id == "audit":
            values = {
                "audit_input": {"metadata": {"task_id": task["task_id"]}, "policy": {"dimensions": ["wording"]}},
                "audit_report": local_audit_report(fallback_stage=self.fallback_stage),
                "audit_report_validation": common,
            }
        elif stage_id == "revision_plan":
            values = {
                "revision_plan": local_revision_plan(fallback_stage=self.fallback_stage, target=self.target),
                "revision_plan_validation": common,
            }
        else:
            raise AssertionError(f"unexpected initial stage: {stage_id}")
        return StageOutcome(values, common, executor={"backend": self.backend_name, "calls": []})


class DeterministicRevisionExecutor:
    backend_name = "deterministic-revision-test"
    is_test_backend = True

    def __init__(self, *, reviser_mode: str = "good", reaudit_mode: str = "resolved", fail_stage: str | None = None, fail_times: int = 1) -> None:
        self.reviser_mode = reviser_mode
        self.reaudit_mode = reaudit_mode
        self.fail_stage = fail_stage
        self.fail_times = fail_times
        self.calls: list[str] = []
        self.records: list[Any] = []
        self.last_response_text = ""

    def run(self, stage: str, system_spec: str, payload: Mapping[str, object], output_schema: Mapping[str, object]):
        self.calls.append(stage)
        if stage == self.fail_stage and self.calls.count(stage) <= self.fail_times:
            raise RuntimeError(f"deterministic failure at {stage}")
        if stage == "reviser":
            unit = copy.deepcopy(dict(payload)["revision_action_contract"])
            revised = str(unit["original_excerpt"]).replace('"', '“', 1)
            if revised.endswith('"'):
                revised = revised[:-1] + '”'
            if self.reviser_mode == "semantic_change":
                revised = "《NewSetting》" + revised
            return {"revision_action_result": {
                "unit_id": unit["unit_id"],
                "action_ids": unit["action_ids"],
                "original_excerpt_hash": unit["original_excerpt_hash"],
                "revised_excerpt": revised,
                "change_summary": "normalize quotation marks",
                "claimed_constraints": {
                    "facts_changed": False,
                    "intent_changed": False,
                    "scene_order_changed": False,
                    "new_setting_added": False,
                },
            }}
        if stage == "reaudit":
            reaudit_input = copy.deepcopy(dict(payload)["reaudit_input"])
            issues = reaudit_input["original_audit_report"].get("issues", [])
            resolution = "resolved" if self.reaudit_mode in {"resolved", "new_issue"} else "unresolved"
            new_issues = []
            if self.reaudit_mode == "new_issue":
                new_issues = [{"issue_id": "revision-new-issue-001", "severity": "minor", "introduced_by_revision": True}]
            release = resolution == "resolved" and not new_issues
            return {"reaudit_report": {
                "metadata": {"task_id": reaudit_input["task_id"], "round": 1, "result": "pass" if release else "fail"},
                "original_issue_resolutions": [
                    {"issue_id": issue["issue_id"], "resolution": resolution, "evidence": "fixture"}
                    for issue in issues
                ],
                "new_issues": new_issues,
                "regression_checks": {"unauthorized_changes": False, "preservation_violations": False, "new_regressions": bool(new_issues)},
                "release_decision": {"release_allowed": release, "requires_upstream_rerun": False},
            }}
        raise AssertionError(f"unexpected revision stage: {stage}")
