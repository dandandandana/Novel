from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Mapping

import yaml

from novel_rag.index import rebuild_isolated_indexes
from novel_rag.outline import import_outline_documents, normalize_sources as _normalize_sources
from novel_rag.planning import EXECUTION_LIST_FIELDS, PlanningExecutorFailure
from novel_rag.scaffold import create_story
from novel_rag.service import load_valid_documents


FIXTURES = Path(__file__).parent / "fixtures" / "planning"
SERIES_MARKER = "series-fixture-human-choice"
VOLUME_MARKER = "volume-fixture-rest-and-next-expedition"
SERIES_MUST_NOT = "series-fixture-no-early-expedition"
SERIES_FORBIDDEN = "series-fixture-forbidden-identity"


def normalize_sources(sources, **kwargs):
    values = [Path(source) for source in sources]
    workspace_root = kwargs.pop("workspace_root", None)
    if workspace_root is None:
        repo_root = Path(__file__).resolve().parents[1]
        try:
            for source in values:
                source.resolve().relative_to(repo_root)
        except ValueError:
            workspace_root = values[0].resolve().parent
        else:
            workspace_root = repo_root
    return _normalize_sources(values, workspace_root=workspace_root, **kwargs)


def write_yaml(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(dict(value), allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")


def _module_document(document_id: str, document_type: str, module_type: str, root: str, sections: list[str]) -> dict[str, Any]:
    section_name = "rule" if document_type == "rule" else "judgment" if document_type == "judgment_spec" else "audit"
    return {
        "metadata": {
            "document_id": document_id,
            "story_id": "__shared__",
            "timeline_id": "global",
            "document_type": document_type,
            "module_type": module_type,
            "title": f"planning fixture {document_id}",
            "status": "active",
            "version": "1.0",
            "priority": "global",
            "enforcement": "mandatory",
        },
        section_name: {
            "purpose": "仅供 Planning Pipeline 隔离结构测试。",
            "required_actions": ["保持来源追踪", "不得生成正文"],
            "output_contract": {"root": root, "required_sections": sections},
        },
    }


def initialize_planning_library(root: Path, *, stories: tuple[str, ...] = ("outline-pipeline-fixture",)) -> Path:
    write_yaml(root / "registry/layout.yaml", {"layout_version": "2.0"})
    write_yaml(root / "registry/stories.yaml", {"stories": []})
    module_defaults = {
        "modules": [
            {"module_type": "rule", "active_versions": ["ruler-planning-test-v1.0"]},
            {"module_type": "judgment_spec", "active_versions": ["judgment-planning-test-v1.0"]},
            {"module_type": "style_audit", "active_versions": ["style-planning-test-v1.0"]},
        ]
    }
    write_yaml(root / "shared/registry/module-defaults.yaml", module_defaults)
    write_yaml(root / "shared/registry/version-map.yaml", {"versions": []})
    write_yaml(
        root / "shared/rules/active/ruler-planning-test-v1.0.yaml",
        _module_document(
            "ruler-planning-test-v1.0", "rule", "ruler", "execution_contract",
            ["identity", "task", "outline_binding", "source_resolution", "continuity_limits", "downstream_requirements"],
        ),
    )
    write_yaml(
        root / "shared/judgment/active/judgment-planning-test-v1.0.yaml",
        _module_document(
            "judgment-planning-test-v1.0", "judgment_spec", "judgment", "generation_plan",
            ["chapter_core", "scene_order", "scenes", "outline_coverage"],
        ),
    )
    style = _module_document("style-planning-test-v1.0", "style_audit", "style", "generation_plan", [])
    style["metadata"].pop("priority")
    style["metadata"].pop("enforcement")
    write_yaml(root / "shared/style-audit/active/style-planning-test-v1.0.yaml", style)
    for story_id in stories:
        create_story(root, story_id=story_id, title=story_id)
    return root / "index"


def import_planning_outlines(
    root: Path,
    index_root: Path,
    *,
    story_id: str = "outline-pipeline-fixture",
    chapter: int = 18,
    include_series: bool = True,
    include_volume: bool = True,
) -> None:
    documents: list[dict[str, Any]] = []
    if include_series:
        source = root / f"{story_id}-series.txt"
        source.write_text("全书总纲：\n1. 为身边的人前进且不辜负他人付出。", encoding="utf-8")
        [series] = normalize_sources([source], story_id=story_id, timeline_id="main", level="series")
        series["outline"]["should_happen"] = [{
            "constraint_id": SERIES_MARKER,
            "content": "立香的长期成长方向必须保留‘为身边的人前进且不辜负他人付出’",
        }]
        series["outline"]["must_not_happen"] = [{
            "constraint_id": SERIES_MUST_NOT,
            "content": "本章不得直接进入第二特异点",
        }]
        series["outline"]["forbidden_reveals"] = [{
            "constraint_id": SERIES_FORBIDDEN,
            "content": "不得在开场汇报提前揭示故尊复现来源",
        }]
        documents.append(series)
    if include_volume:
        source = root / f"{story_id}-volume.txt"
        source.write_text("第四卷：\n1. 战后修正过渡到第二特异点准备。", encoding="utf-8")
        [volume] = normalize_sources(
            [source], story_id=story_id, timeline_id="main", level="volume", volume=4
        )
        volume["outline"]["should_happen"] = [{
            "constraint_id": VOLUME_MARKER,
            "content": "本卷阶段从战后修正过渡到第二特异点准备，不能在本章直接进入下一个特异点",
        }]
        documents.append(volume)
    [chapter_document] = normalize_sources(
        [FIXTURES / "postwar-chapter.txt"], story_id=story_id, timeline_id="main",
        level="chapter", volume=4, chapter=chapter,
    )
    documents.append(chapter_document)
    import_outline_documents(root, index_root, documents)


def rebuild_fixture_indexes(root: Path, index_root: Path) -> None:
    documents, issues = load_valid_documents(root)
    assert not issues, "\n".join(f"{issue.path}: {issue.message}" for issue in issues)
    story_ids = [str(row["story_id"]) for row in yaml.safe_load((root / "registry/stories.yaml").read_text(encoding="utf-8"))["stories"]]
    rebuild_isolated_indexes(index_root, documents, story_ids)


class DeterministicPlanningExecutor:
    """Test-only dependency-injected executor; never selected by the production CLI."""

    backend_name = "deterministic-planning-test"
    is_test_backend = True

    def __init__(self, *, ruler_mode: str = "valid", judgment_mode: str = "valid"):
        self.ruler_mode = ruler_mode
        self.judgment_mode = judgment_mode
        self.calls: list[str] = []

    def run(self, stage: str, system_spec: str, payload: Mapping[str, object], output_schema: Mapping[str, object]):
        self.calls.append(stage)
        mode = self.ruler_mode if stage == "ruler" else self.judgment_mode
        if mode == "timeout":
            raise TimeoutError("deterministic timeout")
        if mode == "provider_failure":
            raise PlanningExecutorFailure("provider", "deterministic provider failure", retryable=True)
        if mode == "workspace_violation":
            raise PlanningExecutorFailure("workspace_violation", "deterministic workspace violation")
        if mode == "malformed":
            return "not: [valid"
        if stage == "ruler":
            return {"execution_contract": self._ruler(payload, mode)}
        return {"generation_plan": self._judgment(payload, mode)}

    @staticmethod
    def _ruler(payload: Mapping[str, object], mode: str) -> dict[str, Any]:
        root = copy.deepcopy(dict(payload)["ruler_input"])
        request = root["task_scope"]
        contract = root["outline_contract"]
        chapter_nodes = [node for node in contract.get("outline_nodes", []) if node.get("scope") == "chapter"]
        stack_sources = copy.deepcopy(contract.get("stack", []))
        coverage = [{
            "outline_node_id": node["node_id"],
            "ruler_disposition": "required",
            "source_trace": copy.deepcopy(node.get("source_trace") or contract.get("source_trace", [])),
        } for node in chapter_nodes]
        constraint_ids = []
        for field in (
            "inherited_goals", "must_happen", "must_preserve", "should_happen", "may_happen",
            "must_not_happen", "required_events", "required_order", "required_dialogue",
            "required_images", "required_reveals", "forbidden_reveals", "character_changes",
            "relationship_changes", "future_hooks",
        ):
            constraint_ids.extend(
                item["constraint_id"] for item in contract.get(field, [])
                if isinstance(item, dict) and item.get("constraint_id")
            )
        execution: dict[str, Any] = {
            "identity": {key: request.get(key) for key in ("story_id", "timeline_id", "arc", "volume", "chapter", "scene")},
            "task": {key: request.get(key) for key in ("task_type", "scene_types", "start_point", "end_point", "target_length", "output_mode", "user_request")},
            "outline_binding": {
                "resolved_contract_id": contract["contract_id"],
                "stack_sources": stack_sources,
                "inherited_constraint_ids": list(dict.fromkeys(constraint_ids)),
                "chapter_node_ids": [node["node_id"] for node in chapter_nodes],
                "chapter_nodes": chapter_nodes,
                "coverage": coverage,
                "hard_override_ids": [
                    row["override_id"] for row in contract.get("override_log", [])
                    if row.get("override_strength") == "hard"
                ],
            },
            "source_resolution": {"accepted_sources": root.get("retrieved_source_index", []), "excluded_sources": []},
            "continuity_limits": {"current_state_only": True},
            "downstream_requirements": {"stop_before_generator": True},
        }
        for field in EXECUTION_LIST_FIELDS:
            execution[field] = copy.deepcopy(contract.get(field, [])) if field in contract else []
        if mode == "blocking_unknown":
            execution["blocking_unknowns"] = [{"unknown_id": "fixture-block", "reason": "fixture"}]
        elif mode == "missing_node_coverage":
            execution["outline_binding"]["coverage"] = coverage[:-1]
        elif mode == "drop_forbidden":
            execution["forbidden_reveals"] = []
        elif mode == "drop_must_not":
            execution["must_not_happen"] = []
        return execution

    @staticmethod
    def _judgment(payload: Mapping[str, object], mode: str) -> dict[str, Any]:
        root = copy.deepcopy(dict(payload)["judgment_input"])
        execution = root["execution_contract"]
        nodes = execution["outline_binding"]["chapter_nodes"]
        scene_ids = ["scene-opening", "scene-information", "scene-relationship-and-close"]
        scene_nodes: dict[str, list[dict[str, Any]]] = {scene_id: [] for scene_id in scene_ids}
        coverage: list[dict[str, Any]] = []
        for index, source in enumerate(nodes, 1):
            scene_id = scene_ids[0 if index <= 3 else 1 if index <= 7 else 2]
            importance = "S" if index == 8 else "A" if index in {3, 4, 5, 7} else "B"
            treatment = (
                "merge" if index in {2, 9}
                else "compress" if index in {1, 6, 10}
                else "expand" if index == 8
                else "preserve"
            )
            weight = 8 if index == 8 else 5 if importance == "A" else 2 if treatment == "compress" else 3
            plan_node_id = f"plan-node-{index:02d}"
            plan_node = {
                "node_id": plan_node_id,
                "source_event_id": source["node_id"],
                "event": source.get("content") or source.get("title"),
                "primary_function": "关系核心" if index == 8 else "信息揭示" if index == 7 else "行动推进",
                "secondary_functions": [],
                "importance": importance,
                "judgment_basis": f"fixture wiring: source order {index} 的功能与因果位置",
                "treatment": treatment,
                "merge_with": "plan-node-01" if index == 2 else "plan-node-10" if index == 9 else None,
                "relative_weight": weight,
                "max_sentences": 18 if index == 8 else 8 if importance == "A" else 3,
                "max_paragraphs": 7 if index == 8 else 3 if importance == "A" else 1,
                "required_effect": source.get("required_result") or source.get("content") or source.get("title"),
                "information_release": "到节点7才解释故尊复现来源" if index == 7 else "按源顺序显露",
                "rendering_authorization": "controlled" if index == 7 else None,
                "allowed_detail": ["动作结果", "人物反应"],
                "forbidden_treatment": ["提前泄底", "人物卡式说明"],
            }
            scene_nodes[scene_id].append(plan_node)
            disposition = "merged" if index in {2, 9} else "compressed" if index in {1, 6, 10} else "expanded" if index == 8 else "preserved"
            coverage.append({
                "outline_node_id": source["node_id"],
                "source_order": index,
                "source_text": source.get("content") or source.get("title"),
                "disposition": disposition,
                "plan_scene_id": scene_id,
                "plan_node_ids": [plan_node_id],
                "merge_target": nodes[0]["node_id"] if index == 2 else nodes[9]["node_id"] if index == 9 and len(nodes) > 9 else None,
                "importance": importance,
                "treatment": treatment,
                "required_effect": plan_node["required_effect"],
                "judgment_basis": plan_node["judgment_basis"],
                "source_trace": copy.deepcopy(source.get("source_trace") or execution["outline_binding"]["stack_sources"]),
            })
        scenes = [{
            "scene_id": scene_id,
            "goal": "完成该段节点的因果转变",
            "viewpoint": "藤丸立香",
            "opening_state": "承接前段",
            "ending_state": "进入下一段",
            "emotional_curve": {"opening_level": 2, "peak_node": items[-1]["node_id"], "ending_level": 3},
            "nodes": items,
        } for scene_id, items in scene_nodes.items()]
        generation = {
            "chapter_core": {
                "chapter_goal": "战后休整完成，并以关系确认和下一次远征准备收束",
                "dramatic_question": "众人如何从战后余波走向下一阶段",
                "emotional_center": "立香与士郎在休整中确认彼此",
                "information_center": "故尊复现来源与灵子转移限制",
                "primary_character_change": "立香与士郎确定关系",
                "required_end_state": "千子村正加入，队伍准备下一特异点",
            },
            "scene_order": scene_ids,
            "scenes": scenes,
            "global_budget": {"target_length": root.get("target_length"), "core_scene_ratio": 0.5, "transition_ratio": 0.1, "dialogue_ratio": 0.45, "description_ratio": 0.25},
            "protected_elements": ["节点1至10的结果", "立香与士郎确定关系"],
            "compression_targets": ["节点2的重复汇报", "节点10的调侃"],
            "deletion_targets": [],
            "style_permissions": ["中文母语感对白", "有限视角信息显露"],
            "final_validation_targets": ["节点覆盖", "非平均预算", "STOP_BEFORE_GENERATOR"],
            "outline_coverage": {"expected_node_count": len(nodes), "covered_node_count": len(nodes), "nodes": coverage},
        }
        if mode == "missing_node_coverage":
            generation["outline_coverage"]["nodes"] = coverage[:-1]
            generation["outline_coverage"]["covered_node_count"] -= 1
        elif mode == "average":
            for node in [node for scene in scenes for node in scene["nodes"]]:
                node.update({"importance": "B", "treatment": "preserve", "relative_weight": 1, "max_sentences": 4, "max_paragraphs": 2})
        return generation
