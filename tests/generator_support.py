from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Mapping

import yaml

from novel_rag.generator import (
    GeneratorExecutorFailure,
    _expected_draft_metadata,
    _node_authorization,
    _node_planned_chars,
    _stable_hash,
    build_generator_input,
    load_generator_planning_handoff,
    select_generator_specs,
)
from novel_rag.planning import build_planning_request, run_planning_pipeline, select_active_modules

from .planning_support import (
    DeterministicPlanningExecutor,
    import_planning_outlines,
    initialize_planning_library,
    rebuild_fixture_indexes,
    write_yaml,
)


GENERATOR_IDS = (
    "generator-global",
    "generator-skeleton",
    "generator-rendering",
    "generator-dialogue",
    "generator-action",
    "generator-emotion",
    "generator-exposition",
)
GENERATOR_DOC_IDS = tuple(f"{value}-v1.0" for value in GENERATOR_IDS)


def _generator_document(generator_id: str) -> dict[str, Any]:
    stage_type = (
        "skeleton" if generator_id == "generator-skeleton"
        else "rendering" if generator_id == "generator-rendering"
        else "master" if generator_id == "generator-global"
        else "protocol"
    )
    return {
        "metadata": {
            "document_id": f"{generator_id}-v1.0",
            "story_id": "__shared__",
            "timeline_id": "global",
            "document_type": "generator_spec",
            "module_type": "generator",
            "generator_id": generator_id,
            "title": f"fixture {generator_id}",
            "generator_scope": "global",
            "task_type": "all",
            "scene_type": "all",
            "priority": "highest" if generator_id in {"generator-global", "generator-skeleton", "generator-rendering"} else "high",
            "enforcement": "mandatory",
            "version": "1.0",
            "status": "active",
            "supersedes": None,
        },
        "generator": {
            "purpose": f"Structural fixture protocol for {generator_id}",
            "required_inputs": ["validated planning handoff"],
            "preconditions": ["planning passed"],
            "stage": {"type": stage_type},
            "applicable_when": {
                "task_types": ["all"],
                "scene_types": ["all"],
                "importance_levels": ["S", "A", "B", "C"],
                "treatments": ["expand", "preserve", "compress", "merge", "omit"],
            },
            "skeleton_protocol": ["cover every planned node"],
            "rendering_protocol": ["render only a passed skeleton"],
            "dialogue_protocol": ["preserve dialogue function"],
            "action_protocol": ["preserve causal order"],
            "emotion_protocol": ["follow planned emotional curve"],
            "exposition_protocol": ["respect forbidden reveals"],
            "budget_policy": {"source": "generation plan"},
            "node_coverage_policy": {"all_nodes": True},
            "style_application_policy": {"facts_immutable": True},
            "output_contract": {"structured_stage_output": True},
            "prohibited_actions": ["write formal story data"],
            "completion_checks": ["coverage and budget validators pass"],
        },
    }


def initialize_generator_library(
    root: Path,
    *,
    stories: tuple[str, ...] = ("outline-pipeline-fixture",),
) -> Path:
    index_root = initialize_planning_library(root, stories=stories)
    defaults_path = root / "shared/registry/module-defaults.yaml"
    defaults = yaml.safe_load(defaults_path.read_text(encoding="utf-8"))
    defaults["modules"].append({"module_type": "generator_spec", "active_versions": list(GENERATOR_DOC_IDS)})
    write_yaml(defaults_path, defaults)
    for generator_id in GENERATOR_IDS:
        write_yaml(
            root / "shared/generator/active/global" / f"{generator_id}-v1.0.yaml",
            _generator_document(generator_id),
        )
    for story_id in stories:
        module_path = root / "stories" / story_id / "registry/module-map.yaml"
        module_map = yaml.safe_load(module_path.read_text(encoding="utf-8"))
        module_map["modules"].append({
            "story_id": story_id,
            "timeline_id": "main",
            "module_type": "generator_spec",
            "active_versions": list(GENERATOR_DOC_IDS),
        })
        write_yaml(module_path, module_map)
    return index_root


def prepare_generator_runtime(
    root: Path,
    *,
    story_id: str = "outline-pipeline-fixture",
    chapter: int = 18,
    target_length: int = 4000,
) -> Path:
    index_root = root / "index"
    import_planning_outlines(root, index_root, story_id=story_id, chapter=chapter)
    rebuild_fixture_indexes(root, index_root)
    request = build_planning_request(
        story_id=story_id,
        timeline_id="main",
        volume=4,
        chapter=chapter,
        task_type="chapter_generation",
        scene_types=["dialogue", "information", "relationship"],
        target_length=target_length,
        output_mode="planning",
        user_request="generator fixture",
    )
    run_planning_pipeline(
        root,
        index_root,
        request,
        executor=DeterministicPlanningExecutor(),
        write_runtime=True,
    )
    return index_root


def build_generator_fixture_context(root: Path, *, story_id: str = "outline-pipeline-fixture"):
    index_root = initialize_generator_library(root, stories=(story_id,))
    prepare_generator_runtime(root, story_id=story_id)
    handoff = load_generator_planning_handoff(root, index_root, story_id=story_id)
    request = handoff.request
    generator_modules = select_generator_specs(
        root,
        index_root,
        story_id=story_id,
        timeline_id=str(request["timeline_id"]),
        task_type=str(request["task_type"]),
        scene_types=request.get("scene_types", []),
    )
    style_modules = select_active_modules(
        root,
        story_id=story_id,
        timeline_id=str(request["timeline_id"]),
        module_type="style_audit",
    )
    generator_input_wrapper = build_generator_input(handoff, generator_modules, style_modules)
    return index_root, handoff, generator_modules, style_modules, generator_input_wrapper


def _constraint_ids(rows: Any) -> list[str]:
    if not isinstance(rows, list):
        return []
    return [
        str(row["constraint_id"])
        for row in rows
        if isinstance(row, dict) and row.get("constraint_id")
    ]


def _source_trace(generator_input: Mapping[str, Any]) -> list[Any]:
    stack = generator_input.get("execution_contract", {}).get("outline_binding", {}).get("stack_sources", [])
    return copy.deepcopy(stack) if isinstance(stack, list) and stack else ["fixture-source"]


def _desired_size(node: Mapping[str, Any], planned: int, stage: str, before: int | None, mode: str) -> int:
    importance = str(node.get("importance"))
    treatment = str(node.get("treatment"))
    if importance == "C":
        return 0
    if mode == "average":
        return 80
    if stage == "skeleton":
        ratio = 0.30 if treatment in {"merge", "compress"} else 0.40 if importance == "B" else 0.50 if importance == "A" else 0.72
        size = max(28, int(planned * ratio))
        if mode == "b_expanded" and importance == "B":
            return max(size, int(planned * 1.4))
        return size
    assert before is not None
    if importance == "S":
        return max(before + 20, int(before * 1.30))
    if importance == "A" and _node_authorization(node) == "controlled_enhancement":
        return max(before + 12, int(before * 1.22))
    if mode == "unauthorized_a" and importance == "A" and _node_authorization(node) == "preserve_only":
        return max(before + 20, int(before * 1.30))
    if mode == "b_expanded" and importance == "B":
        return max(before + 20, int(before * 1.30))
    return before


def _fit_segment(base: str, size: int) -> str:
    if size <= 0:
        return ""
    seed = base.strip() or "事件发生"
    filler = "。行动得到反馈，人物据此调整下一步"
    text = seed
    while len(text) < size:
        text += filler
    return text[:size]


def _build_output(
    generator_input: Mapping[str, Any],
    *,
    stage: str,
    mode: str,
    skeleton_output: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    plan_nodes = [
        copy.deepcopy(node)
        for scene in generator_input["generation_plan"]["scenes"]
        for node in scene["nodes"]
    ]
    plan_by_id = {str(node["node_id"]): node for node in plan_nodes}
    planned = _node_planned_chars(generator_input)
    before_rows = {
        str(row["plan_node_id"]): row
        for row in (skeleton_output or {}).get("draft_coverage", {}).get("nodes", [])
    }
    group_for: dict[str, str] = {}
    for node in plan_nodes:
        node_id = str(node["node_id"])
        target = str(node.get("merge_with") or "") if node.get("treatment") == "merge" else ""
        group_for[node_id] = target or node_id
        if target:
            group_for[target] = target
    group_order: list[str] = []
    for node in plan_nodes:
        group = group_for[str(node["node_id"])]
        if node.get("importance") != "C" and group not in group_order:
            group_order.append(group)
    group_members: dict[str, list[dict[str, Any]]] = {group: [] for group in group_order}
    for node in plan_nodes:
        group = group_for[str(node["node_id"])]
        if group in group_members:
            group_members[group].append(node)
    segments: dict[str, str] = {}
    for group in group_order:
        members = group_members[group]
        anchor = plan_by_id.get(group, members[-1])
        before = int(before_rows.get(str(anchor["node_id"]), {}).get("actual_size", 0)) if skeleton_output else None
        size = _desired_size(anchor, planned[str(anchor["node_id"])], stage, before, mode)
        base = "；".join(str(member.get("event") or member["node_id"]) for member in members)
        segments[group] = _fit_segment(base, size)
    content_parts: list[str] = []
    spans: dict[str, tuple[int, int]] = {}
    cursor = 0
    for group in group_order:
        if content_parts:
            content_parts.append("\n\n")
            cursor += 2
        segment = segments[group]
        start = cursor
        content_parts.append(segment)
        cursor += len(segment)
        spans[group] = (start, cursor)
    content = "".join(content_parts)
    rows: list[dict[str, Any]] = []
    trace = _source_trace(generator_input)
    for node in plan_nodes:
        node_id = str(node["node_id"])
        importance = str(node.get("importance"))
        treatment = str(node.get("treatment"))
        group = group_for[node_id]
        span_list = [] if importance == "C" else [{"start": spans[group][0], "end": spans[group][1]}]
        actual = 0 if importance == "C" else spans[group][1] - spans[group][0]
        status = "omitted" if importance == "C" else "merged" if treatment == "merge" else "compressed" if treatment == "compress" else "covered"
        rows.append({
            "plan_node_id": node_id,
            "outline_node_ids": [str(node.get("source_event_id"))],
            "importance": importance,
            "treatment": treatment,
            "merge_with": node.get("merge_with"),
            "budget": {
                "planned_chars": planned[node_id],
                "max_sentences": node.get("max_sentences"),
                "max_paragraphs": node.get("max_paragraphs"),
                "relative_weight": node.get("relative_weight"),
            },
            "authorization": _node_authorization(node),
            "status": status,
            "output_spans": span_list,
            "actual_size": actual,
            "deviations": [],
            "source_trace": copy.deepcopy(trace),
        })
    metadata = _expected_draft_metadata(
        generator_input,
        stage="skeleton" if stage == "skeleton" else "rendered",
        based_on_skeleton=None if stage == "skeleton" else _stable_hash(skeleton_output["content"]),
    )
    metadata["generated_at"] = "2026-07-26T00:00:00+00:00"
    output = {
        "draft_metadata": metadata,
        "content": content,
        "draft_coverage": {"nodes": rows},
        "declarations": {
            "must_happen_ids": _constraint_ids(generator_input["execution_contract"].get("must_happen", [])),
            "forbidden_reveals_absent": True,
            "introduced_settings": [],
            "relationship_changes": [],
            "introduced_symbols": [],
            "introduced_memories": [],
            "workflow_exposed": False,
        },
        "factual_events": [
            {"plan_node_id": str(node["node_id"]), "event": node.get("event")}
            for node in plan_nodes if node.get("importance") != "C"
        ],
    }
    if mode == "missing_coverage":
        output["draft_coverage"]["nodes"].pop()
    elif mode == "missing_nodes_root":
        output["draft_coverage"] = copy.deepcopy(output["draft_coverage"]["nodes"])
    elif mode == "forbidden_reveal":
        forbidden = generator_input["execution_contract"].get("forbidden_reveals", [])
        if forbidden:
            output["content"] += "\n\n" + str(forbidden[0].get("content"))
        output["declarations"]["forbidden_reveals_absent"] = False
    elif mode == "new_setting":
        output["declarations"]["introduced_settings"] = ["fixture unauthorized setting"]
    elif mode == "relationship_change":
        output["declarations"]["relationship_changes"] = ["fixture unauthorized relationship"]
    elif mode == "new_symbol":
        output["declarations"]["introduced_symbols"] = ["fixture symbol"]
    elif mode == "new_memory":
        output["declarations"]["introduced_memories"] = ["fixture memory"]
    elif mode == "reorder":
        output["draft_coverage"]["nodes"][0], output["draft_coverage"]["nodes"][1] = output["draft_coverage"]["nodes"][1], output["draft_coverage"]["nodes"][0]
    elif mode == "split_merged":
        merged = next(row for row in output["draft_coverage"]["nodes"] if row["status"] == "merged")
        merged["output_spans"] = [{"start": 0, "end": min(10, len(content))}]
        merged["actual_size"] = merged["output_spans"][0]["end"]
    return output


class DeterministicGeneratorExecutor:
    """Test-only structured executor; it is never reachable from the production CLI."""

    backend_name = "deterministic-generator-test"
    is_test_backend = True

    def __init__(
        self,
        *,
        skeleton_mode: str = "valid",
        rendering_mode: str = "valid",
        supports_coverage_repair: bool = False,
        coverage_repair_mode: str = "valid",
    ):
        self.skeleton_mode = skeleton_mode
        self.rendering_mode = rendering_mode
        self.supports_coverage_repair = supports_coverage_repair
        self.coverage_repair_mode = coverage_repair_mode
        self.calls: list[str] = []
        self._last_generator_input: dict[str, Any] | None = None
        self._last_skeleton: dict[str, Any] | None = None

    def run(self, stage: str, system_spec: str, payload: Mapping[str, object], output_schema: Mapping[str, object]):
        self.calls.append(stage)
        if stage in {"generator_skeleton_coverage_repair", "generator_rendering_coverage_repair"}:
            if not self.supports_coverage_repair or self._last_generator_input is None:
                raise GeneratorExecutorFailure("provider", "fixture coverage repair unsupported")
            protocol_stage = "skeleton" if stage == "generator_skeleton_coverage_repair" else "rendering"
            output = _build_output(
                self._last_generator_input,
                stage=protocol_stage,
                mode="valid",
                skeleton_output=self._last_skeleton if protocol_stage == "rendering" else None,
            )
            if self.coverage_repair_mode == "missing_in_draft":
                output["draft_coverage"]["nodes"][0].update({
                    "status": "missing_in_draft",
                    "output_spans": [],
                    "actual_size": 0,
                })
            elif self.coverage_repair_mode == "change_importance":
                output["draft_coverage"]["nodes"][0]["importance"] = "C"
            elif self.coverage_repair_mode == "change_treatment":
                output["draft_coverage"]["nodes"][0]["treatment"] = "expand"
            elif self.coverage_repair_mode == "change_merge":
                merged = next(
                    row for row in output["draft_coverage"]["nodes"]
                    if row.get("treatment") == "merge"
                )
                merged["merge_with"] = None
            elif self.coverage_repair_mode == "change_draft_hash":
                output["draft_coverage"]["draft_hash"] = "0" * 64
            elif self.coverage_repair_mode == "whole_draft":
                content = str(dict(payload)["coverage_repair_input"]["immutable_draft"]["content"])
                for row in output["draft_coverage"]["nodes"]:
                    if row["importance"] != "C":
                        row["output_spans"] = [{"start": 0, "end": len(content)}]
                        row["actual_size"] = len(content)
            result = {"draft_coverage": output["draft_coverage"]}
            if self.coverage_repair_mode == "extra_root":
                result["content"] = "forbidden replacement draft"
            return result
        mode = self.skeleton_mode if stage == "generator_skeleton" else self.rendering_mode
        if mode == "timeout":
            raise TimeoutError("fixture timeout")
        if mode == "provider_failure":
            raise GeneratorExecutorFailure("provider", "fixture provider failure", retryable=True)
        if mode == "workspace_violation":
            raise GeneratorExecutorFailure("workspace_violation", "fixture workspace violation")
        if mode == "malformed":
            return "not: [valid"
        generator_input = copy.deepcopy(dict(payload)["generator_input"])
        self._last_generator_input = copy.deepcopy(generator_input)
        if stage == "generator_skeleton":
            result = _build_output(generator_input, stage="skeleton", mode=mode)
            self._last_skeleton = copy.deepcopy(result)
            return {"skeleton_output": result}
        skeleton = copy.deepcopy(dict(payload)["validated_skeleton"])
        self._last_skeleton = copy.deepcopy(skeleton)
        return {"rendering_output": _build_output(
            generator_input,
            stage="rendering",
            mode=mode,
            skeleton_output=skeleton,
        )}
