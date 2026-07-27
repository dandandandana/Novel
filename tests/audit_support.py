from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Mapping

import yaml

from novel_rag.audit import AUDIT_DIMENSIONS, _highest_severity, _recommended_fallback
from novel_rag.generator import run_generator_rendering_pipeline, run_generator_skeleton_pipeline

from .generator_support import (
    DeterministicGeneratorExecutor,
    initialize_generator_library,
    prepare_generator_runtime,
)
from .planning_support import rebuild_fixture_indexes, write_yaml


AUDIT_IDS = (
    "audit-master",
    "audit-ruler-compliance",
    "audit-outline-canon",
    "audit-continuity",
    "audit-character",
    "audit-judgment-execution",
    "audit-structure",
    "audit-style",
    "audit-wording",
)
AUDIT_DOC_IDS = tuple(f"{value}-v1.0" for value in AUDIT_IDS)


def _dimension(audit_id: str) -> str:
    return {
        "audit-master": "master",
        "audit-ruler-compliance": "ruler_compliance",
        "audit-outline-canon": "outline_canon",
        "audit-continuity": "continuity",
        "audit-character": "character",
        "audit-judgment-execution": "judgment_execution",
        "audit-structure": "structure",
        "audit-style": "style",
        "audit-wording": "wording",
    }[audit_id]


def audit_document(
    audit_id: str,
    *,
    document_id: str | None = None,
    story_id: str = "__shared__",
    timeline_id: str = "global",
    scope: str | None = None,
    priority: str = "highest",
    enforcement: str = "mandatory",
    status: str = "active",
) -> dict[str, Any]:
    dimension = _dimension(audit_id)
    scope = scope or ("global" if dimension == "master" else "dimension")
    dimensions = list(AUDIT_DIMENSIONS) if audit_id == "audit-master" else [dimension]
    fallback_allowed = (
        ["generator_rendering", "local_revision", "none"] if dimension == "style"
        else ["local_revision", "none"] if dimension == "wording"
        else ["ruler", "judgment", "generator_skeleton", "generator_rendering", "local_revision", "none"]
    )
    return {
        "metadata": {
            "document_id": document_id or f"{audit_id}-v1.0",
            "story_id": story_id,
            "timeline_id": timeline_id,
            "document_type": "audit_spec",
            "module_type": "audit",
            "audit_id": audit_id,
            "title": f"fixture {audit_id}",
            "audit_scope": scope,
            "dimension": dimension,
            "task_type": "all",
            "scene_type": "all",
            "priority": priority,
            "enforcement": enforcement,
            "version": "1.0",
            "status": status,
            "supersedes": None,
        },
        "audit": {
            "purpose": f"Fixture protocol for {audit_id}",
            "required_inputs": ["validated generator handoff"],
            "applicable_when": {"task_types": ["all"], "scene_types": ["all"], "dimensions": dimensions},
            "dimensions": dimensions,
            "checks": [{"check_id": f"{audit_id}-check", "check_mode": "hybrid", "default_severity": "major", "description": "fixture check"}],
            "evidence_policy": {"required_fields": ["draft_spans", "source_ids"], "source_trace_required": True},
            "severity_policy": {"allowed": ["critical", "major", "moderate", "minor", "cosmetic"], "default": "major"},
            "threshold_policy": {"critical_allowed": 0, "major_allowed": 0},
            "auto_fix_policy": {"critical": False, "major": False, "moderate": "plan_only", "minor": "local_plan_only", "cosmetic": "local_plan_only"},
            "fallback_policy": {"allowed": fallback_allowed, "default": "none"},
            "rerun_conditions": {"fixture": "none"},
            "preserve_mandatory_checks": True,
            "prohibited_fixes": ["write production files"],
            "report_contract": {"evidence_required": True},
            "revision_contract": {"plan_only": True},
            "completion_criteria": ["fixture complete"],
        },
    }


def initialize_audit_library(root: Path, *, stories: tuple[str, ...] = ("outline-pipeline-fixture",)) -> Path:
    index_root = initialize_generator_library(root, stories=stories)
    defaults_path = root / "shared/registry/module-defaults.yaml"
    defaults = yaml.safe_load(defaults_path.read_text(encoding="utf-8"))
    defaults["modules"].append({"module_type": "audit_spec", "active_versions": list(AUDIT_DOC_IDS)})
    write_yaml(defaults_path, defaults)
    version_path = root / "shared/registry/version-map.yaml"
    versions = yaml.safe_load(version_path.read_text(encoding="utf-8"))
    for document_id in AUDIT_DOC_IDS:
        versions["versions"].append({"document_family": document_id.removesuffix("-v1.0"), "current": document_id})
    write_yaml(version_path, versions)
    for audit_id in AUDIT_IDS:
        write_yaml(root / "shared/audit/active/global" / f"{audit_id}-v1.0.yaml", audit_document(audit_id))
    for current_story in stories:
        module_path = root / "stories" / current_story / "registry/module-map.yaml"
        module_map = yaml.safe_load(module_path.read_text(encoding="utf-8"))
        module_map["modules"].append({"story_id": current_story, "timeline_id": "main", "module_type": "audit_spec", "active_versions": list(AUDIT_DOC_IDS)})
        write_yaml(module_path, module_map)
    return index_root


def prepare_audit_runtime(root: Path, *, story_id: str = "outline-pipeline-fixture") -> Path:
    index_root = initialize_audit_library(root, stories=(story_id,))
    prepare_generator_runtime(root, story_id=story_id)
    executor = DeterministicGeneratorExecutor()
    run_generator_skeleton_pipeline(root, index_root, story_id=story_id, executor=executor, write_runtime=True)
    run_generator_rendering_pipeline(root, index_root, story_id=story_id, executor=executor, write_runtime=True)
    return index_root


def _issue(audit_input: Mapping[str, Any], mode: str) -> dict[str, Any]:
    settings = {
        "ruler_violation": ("ruler_compliance", "critical", "RULER_FORBIDDEN_REVEAL", "ruler", "hybrid"),
        "judgment_violation": ("judgment_execution", "major", "JUDGMENT_WEIGHT", "judgment", "hybrid"),
        "continuity": ("continuity", "major", "CONTINUITY_KNOWLEDGE", "generator_skeleton", "semantic"),
        "character": ("character", "major", "CHARACTER_MOTIVATION", "judgment", "semantic"),
        "style_only": ("style", "moderate", "STYLE_NATIVE_DIALOGUE", "generator_rendering", "semantic"),
        "wording_only": ("wording", "cosmetic", "WORDING_PUNCTUATION", "local_revision", "semantic"),
    }
    dimension, severity, code, fallback, check_mode = settings[mode]
    content = audit_input["rendered_draft"]["content"]
    rows = audit_input["draft_coverage"]["nodes"]
    plan_node = str(rows[0]["plan_node_id"])
    source_ids = list(audit_input["provenance"].get("source_ids", [])) or ["fixture-source"]
    end = min(max(1, len(content)), 16)
    return {
        "issue_id": f"issue-{mode}",
        "dimension": dimension,
        "severity": severity,
        "check_mode": check_mode,
        "code": code,
        "title": f"fixture {mode}",
        "description": f"Detected fixture condition: {mode}",
        "evidence": {"draft_spans": [{"start": 0, "end": end}], "source_ids": source_ids, "plan_node_ids": [plan_node], "contract_items": ["fixture-contract"]},
        "expected": "fixture expected behavior",
        "actual": "fixture observed behavior",
        "affected_scope": {"draft_spans": [{"start": 0, "end": end}]},
        "fix_scope": {"dimension": dimension, "plan_node_ids": [plan_node]},
        "auto_fix_allowed": severity in {"minor", "cosmetic"},
        "fallback_stage": fallback,
        "blocks_release": severity in {"critical", "major"},
        "dependencies": [],
        "source_trace": source_ids,
    }


class DeterministicAuditExecutor:
    """Test-only executor. Production CLI has no route to this backend."""

    backend_name = "deterministic-audit-test"
    is_test_backend = True

    def __init__(self, mode: str = "good"):
        self.mode = mode
        self.calls: list[str] = []

    def run(self, stage: str, system_spec: str, payload: Mapping[str, object], output_schema: Mapping[str, object]):
        self.calls.append(stage)
        if self.mode == "timeout":
            raise TimeoutError("fixture timeout")
        if self.mode == "malformed":
            return "not: [valid"
        audit_input = copy.deepcopy(dict(payload)["audit_input"])
        issues = [] if self.mode == "good" else [_issue(audit_input, self.mode)]
        by_dimension = {dimension: [] for dimension in AUDIT_DIMENSIONS}
        for issue in issues:
            by_dimension[issue["dimension"]].append(issue["issue_id"])
        dimension_results = []
        for dimension in AUDIT_DIMENSIONS:
            current = by_dimension[dimension]
            current_issues = [issue for issue in issues if issue["dimension"] == dimension]
            blocking = any(issue["severity"] in {"critical", "major"} for issue in current_issues)
            dimension_results.append({
                "dimension": dimension,
                "status": "fail" if blocking else "pass_with_warnings" if current else "pass",
                "checks_total": 1,
                "checks_passed": 0 if current else 1,
                "issues": current,
            })
        blocking_count = sum(1 for issue in issues if issue["severity"] in {"critical", "major"})
        fallback = _recommended_fallback(issues)
        release = blocking_count == 0
        result = "fail" if not release else "pass_with_warnings" if issues else "pass"
        counts = {severity: sum(1 for issue in issues if issue["severity"] == severity) for severity in ("critical", "major", "moderate", "minor", "cosmetic")}
        meta = audit_input["metadata"]
        return {
            "audit_report": {
                "metadata": {"task_id": meta["task_id"], "audit_run_id": meta["audit_run_id"], "status": "runtime", "result": result, "highest_severity": _highest_severity(issues), "created_at": "2026-07-26T00:00:00+00:00"},
                "summary": {"issue_count": len(issues), "blocking_count": blocking_count, "rerun_required": fallback not in {"none", "local_revision"}, "recommended_fallback_stage": fallback, "severity_counts": counts},
                "dimension_results": dimension_results,
                "issues": issues,
                "completion": {"mandatory_checks_complete": True, "unresolved_critical": counts["critical"], "unresolved_major": counts["major"], "release_allowed": release},
            }
        }
