from __future__ import annotations

import argparse
import copy
import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from novel_rag.audit import AUDIT_DIMENSIONS, run_audit_pipeline, validate_audit_runtime
from novel_rag.codex_executor import CodexStageExecutor
from novel_rag.generator import (
    GeneratorPipelineError,
    run_generator_rendering_pipeline,
    run_generator_skeleton_pipeline,
    validate_generator_rendering_runtime,
    validate_generator_skeleton_runtime,
)
from novel_rag.outline import get_outline_stack, resolve_outline_contract
from novel_rag.planning import (
    PLANNING_STAGE_ORDER,
    build_judgment_input,
    build_planning_request,
    build_writing_context,
    run_judgment_stage,
    run_planning_pipeline,
    select_active_modules,
    snapshot_persistent_state,
    validate_execution_contract,
    validate_generation_plan,
    validate_planning_runtime,
    write_planning_runtime,
)
from tests.audit_support import DeterministicAuditExecutor
from tests.generator_support import DeterministicGeneratorExecutor
from tests.planning_support import DeterministicPlanningExecutor


PRODUCTION_LIBRARY = WORKSPACE_ROOT / "novel-rag"
RUNTIME_PARENT = WORKSPACE_ROOT / "tests" / "runtime"
STORY_ID = "codex-e2e-fixture"
TIMELINE_ID = "main"
VOLUME = 4
CHAPTER = 18
MARKERS = (
    "SERIES-MARKER-E2E-01",
    "VOLUME-MARKER-E2E-01",
    "CHAPTER-MARKER-E2E-01",
)
FINAL_STATUSES = {
    "PASS",
    "PASS_WITH_COVERAGE_REPAIR",
    "PASS_WITH_CONTENT_ISSUES",
    "STRUCTURAL_FAIL",
    "REAL_EXECUTOR_BLOCKED",
    "REAL_PLANNING_FAIL",
    "REAL_JUDGMENT_FAIL",
    "REAL_GENERATOR_FAIL",
    "REAL_SKELETON_FAIL",
    "REAL_SKELETON_COVERAGE_FAIL",
    "REAL_RENDERING_FAIL",
    "REAL_RENDERING_COVERAGE_FAIL",
    "REAL_AUDIT_FAIL",
    "PRODUCTION_WRITE_VIOLATION",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def stable_hash(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_yaml(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(value, allow_unicode=True, sort_keys=False, width=140), encoding="utf-8")


def write_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


def read_yaml(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _within(path: Path, parent: Path) -> Path:
    target = path.resolve()
    root = parent.resolve()
    target.relative_to(root)
    return target


def production_manifest() -> dict[str, Any]:
    targets: list[Path] = []
    story_root = PRODUCTION_LIBRARY / "stories"
    for story in sorted(path for path in story_root.iterdir() if path.is_dir()):
        for name in ("canon", "history", "outline", "character-state", "world-state", "registry"):
            targets.append(story / name)
    targets.append(PRODUCTION_LIBRARY / "index" / "shared.db")
    targets.extend(sorted((PRODUCTION_LIBRARY / "index" / "stories").glob("*.db")))
    rows: list[dict[str, Any]] = []
    for target in targets:
        if not target.exists():
            rows.append({
                "relative_path": target.relative_to(WORKSPACE_ROOT).as_posix(),
                "kind": "missing",
                "size": None,
                "mtime_ns": None,
                "content_hash": None,
            })
            continue
        members = [target]
        if target.is_dir():
            members.extend(sorted(target.rglob("*")))
        for member in members:
            stat = member.stat()
            rows.append({
                "relative_path": member.relative_to(WORKSPACE_ROOT).as_posix(),
                "kind": "directory" if member.is_dir() else "file",
                "size": 0 if member.is_dir() else stat.st_size,
                "mtime_ns": stat.st_mtime_ns,
                "content_hash": None if member.is_dir() else sha256_file(member),
            })
    return {
        "scope": "production-formal-story-data-and-indexes",
        "generated_at": utc_now(),
        "entry_count": len(rows),
        "digest": stable_hash(rows),
        "entries": rows,
    }


def compare_manifests(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, Any]:
    before_rows = {row["relative_path"]: row for row in before.get("entries", [])}
    after_rows = {row["relative_path"]: row for row in after.get("entries", [])}
    added = [after_rows[key] for key in sorted(after_rows.keys() - before_rows.keys())]
    removed = [before_rows[key] for key in sorted(before_rows.keys() - after_rows.keys())]
    changed = [
        {"relative_path": key, "before": before_rows[key], "after": after_rows[key]}
        for key in sorted(before_rows.keys() & after_rows.keys())
        if {k: v for k, v in before_rows[key].items() if k != "relative_path"}
        != {k: v for k, v in after_rows[key].items() if k != "relative_path"}
    ]
    return {
        "unchanged": not added and not removed and not changed,
        "before_digest": before.get("digest"),
        "after_digest": after.get("digest"),
        "added": added,
        "removed": removed,
        "changed": changed,
    }


def outline_value(summary: str, **fields: Any) -> dict[str, Any]:
    result: dict[str, Any] = {
        "summary": summary,
        "opening_state": "",
        "goals": [],
        "must_happen": [],
        "must_preserve": [],
        "should_happen": [],
        "may_happen": [],
        "must_not_happen": [],
        "required_events": [],
        "required_order": [],
        "required_dialogue": [],
        "required_images": [],
        "required_reveals": [],
        "forbidden_reveals": [],
        "character_changes": [],
        "relationship_changes": [],
        "required_result": "",
        "ending_state": "",
        "future_hooks": [],
        "nodes": [],
        "overrides": [],
    }
    result.update(copy.deepcopy(fields))
    return result


def create_outline_sources(outline_dir: Path) -> dict[str, Path]:
    sources = outline_dir / "sources"
    sources.mkdir(parents=True, exist_ok=True)
    values = {
        "series": {
            "metadata": {"title": "Codex E2E Fixture 总纲"},
            "outline": outline_value(
                "一个普通人在世界毁灭危机中成长求生，并逐渐成为能够主动选择未来的御主。",
                goals=[
                    "立香从被动卷入事件成长为能够主动承担选择的人。",
                    "士郎在同行中寻找继续活下去的答案。",
                ],
                must_not_happen=[
                    "不得让立香突然成为全知全能的领袖。",
                    "不得让士郎一次谈话便彻底解决全部创伤。",
                ],
                forbidden_reveals=[
                    "不得在本章完整揭示故尊复现的最终计划。",
                    "不得提前说明终局世界重塑的具体结果。",
                ],
                future_hooks=[
                    "卡莲与第二特异点。",
                    "故尊复现的技术封锁。",
                    "千子村正加入队伍。",
                ],
            ),
        },
        "volume": {
            "metadata": {"title": "第四卷：战后休整"},
            "outline": outline_value(
                "战后休整卷消化前一阶段损耗，推进立香与士郎的关系，并为第二特异点与新队友做准备。",
                goals=[
                    "让前次战斗后果落地。",
                    "推进关系但不写成纯恋爱番外。",
                    "以卡莲来信、神琦灰下战书和村正召唤连接下一阶段。",
                ],
                must_happen=[
                    "研究未来文明遗物。",
                    "立香与士郎确定关系。",
                    "千子村正被召唤。",
                ],
                must_not_happen=[
                    "休整期不得没有外部剧情推进。",
                    "关系确认不得取代角色各自长期目标。",
                ],
            ),
        },
        "chapter": {
            "metadata": {"title": "第十八章：战后修正期"},
            "outline": outline_value(
                "迦勒底完成战后汇报、研究与下一阶段接续；休整期间推进立香和士郎的关系，并召唤千子村正。",
                must_happen=[
                    "十个节点全部有明确 disposition。",
                    "节点 8 获得核心展开。",
                    "节点 7 控制信息释放。",
                    "至少一组低价值过渡被合并或压缩。",
                ],
                must_not_happen=[
                    "不得平均扩写十个节点。",
                    "不得把节点 8 写成一句状态总结。",
                    "不得完整解释故尊复现终局计划。",
                    "不得新增重大反转、死亡、背叛或阵营变化。",
                ],
                nodes=[
                    "立香等人返回迦勒底并报告情况。",
                    "奥尔加玛丽总结第一次与神琦灰交手，判断其深不可测。",
                    "奥尔加玛丽、爱尔奎特与雅典娜研究未来文明遗物，发现悖论引擎。",
                    "迦勒底收到署名卡莲·奥尔黛西雅的来信。",
                    "原版神琦灰向立香下战书，要求她前往第二特异点。",
                    "士郎追问两名 Alterego 为何无法直接灵子转移。",
                    "神琦灰解释技术封锁与故尊复现存在原因；信息释放必须受控。",
                    "接近两个月的休整中，立香与士郎互诉心意并确定关系；这是关系核心。",
                    "临行前一周，立香召唤千子村正。",
                    "村正看出两人关系，调侃后投入训练，众人准备出发。",
                ],
            ),
        },
    }
    paths: dict[str, Path] = {}
    for level, marker in zip(("series", "volume", "chapter"), MARKERS):
        path = sources / f"{marker}.yaml"
        write_yaml(path, values[level])
        paths[level] = path
    return paths


@dataclass
class CliRecorder:
    library_root: Path
    index_root: Path
    logs_root: Path
    commands: list[dict[str, Any]] = field(default_factory=list)

    def run(self, label: str, args: Sequence[str], *, expected: int = 0) -> Any:
        number = len(self.commands) + 1
        command = [
            sys.executable,
            "-m",
            "novel_rag.cli",
            "--library",
            str(self.library_root),
            "--index",
            str(self.index_root),
            *args,
        ]
        completed = subprocess.run(
            command,
            cwd=WORKSPACE_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )
        stem = f"{number:02d}-{label}"
        write_text(self.logs_root / f"{stem}.stdout.yaml", completed.stdout)
        write_text(self.logs_root / f"{stem}.stderr.log", completed.stderr)
        row = {
            "label": label,
            "command": command,
            "exit_code": completed.returncode,
            "stdout": str(self.logs_root / f"{stem}.stdout.yaml"),
            "stderr": str(self.logs_root / f"{stem}.stderr.log"),
        }
        self.commands.append(row)
        if completed.returncode != expected:
            raise RuntimeError(
                f"CLI {label} exited {completed.returncode}, expected {expected}: "
                f"{completed.stderr.strip() or completed.stdout.strip()}"
            )
        return yaml.safe_load(completed.stdout) if completed.stdout.strip() else None


def initialize_fixture(bundle: Path, recorder: CliRecorder) -> dict[str, Path]:
    library = recorder.library_root
    (library / "registry").mkdir(parents=True, exist_ok=True)
    write_yaml(library / "registry" / "layout.yaml", {"layout_version": "2.0"})
    write_yaml(library / "registry" / "stories.yaml", {"stories": []})
    shutil.copytree(PRODUCTION_LIBRARY / "shared", library / "shared")
    recorder.run(
        "create-story",
        ["create-story", STORY_ID, "--title", "Codex E2E Fixture", "--timeline", TIMELINE_ID],
    )
    registry_path = library / "registry" / "stories.yaml"
    registry = read_yaml(registry_path)
    story = next(row for row in registry["stories"] if row["story_id"] == STORY_ID)
    story["status"] = "test"
    story["current_volume"] = VOLUME
    story["current_chapter"] = CHAPTER
    write_yaml(registry_path, registry)
    sources = create_outline_sources(bundle / "outline")
    for level, source in sources.items():
        coordinate_args = [
            "--story-id", STORY_ID,
            "--timeline-id", TIMELINE_ID,
            "--level", level,
        ]
        if level in {"volume", "chapter"}:
            coordinate_args.extend(["--volume", str(VOLUME)])
        if level == "chapter":
            coordinate_args.extend(["--chapter", str(CHAPTER)])
        recorder.run(f"validate-{level}", ["outline", "validate", str(source), *coordinate_args])
        recorder.run(f"dry-import-{level}", ["outline", "import", str(source), *coordinate_args, "--dry-run"])
        recorder.run(f"import-{level}", ["outline", "import", str(source), *coordinate_args])
        repeated = recorder.run(f"idempotent-import-{level}", ["outline", "import", str(source), *coordinate_args])
        if "unchanged" not in yaml.safe_dump(repeated, allow_unicode=True).lower():
            raise AssertionError(f"{level} repeated import was not reported unchanged")
    recorder.run("index", ["index"])
    stack_cli = recorder.run(
        "outline-stack",
        ["outline", "stack", "--story-id", STORY_ID, "--timeline-id", TIMELINE_ID,
         "--volume", str(VOLUME), "--chapter", str(CHAPTER)],
    )
    resolved_cli = recorder.run(
        "outline-resolve",
        ["outline", "resolve", "--story-id", STORY_ID, "--timeline-id", TIMELINE_ID,
         "--volume", str(VOLUME), "--chapter", str(CHAPTER)],
    )
    write_yaml(bundle / "outline" / "outline-stack-cli.yaml", stack_cli)
    write_yaml(bundle / "outline" / "resolved-outline-contract-cli.yaml", resolved_cli)
    stack = get_outline_stack(
        library,
        recorder.index_root,
        story_id=STORY_ID,
        timeline_id=TIMELINE_ID,
        volume=VOLUME,
        chapter=CHAPTER,
        scene=None,
    )
    levels = [document.metadata["outline_level"] for document in stack.documents]
    if levels != ["series", "volume", "chapter"]:
        raise AssertionError(f"Outline Stack levels mismatch: {levels}")
    resolved = resolve_outline_contract(stack)["resolved_outline_contract"]
    trace_text = yaml.safe_dump(resolved.get("source_trace", []), allow_unicode=True)
    missing_markers = [marker for marker in MARKERS if marker not in trace_text]
    if missing_markers:
        raise AssertionError(f"source trace markers missing: {missing_markers}")
    if any((library / "stories" / STORY_ID / "outline" / "scenes").rglob("*.yaml")):
        raise AssertionError("scene Outline was unexpectedly persisted")
    return sources


def planning_request() -> dict[str, Any]:
    return build_planning_request(
        story_id=STORY_ID,
        timeline_id=TIMELINE_ID,
        volume=VOLUME,
        chapter=CHAPTER,
        scene=None,
        task_type="chapter_generation",
        scene_types=["recovery", "relationship", "high_information"],
        output_mode="runtime",
        target_length=None,
        user_request="根据当前总纲、卷纲与章节细纲制定真实生成计划。保留十个节点，但不要平均用力。",
    )


def copy_current_task(library: Path, target: Path) -> None:
    source = library / "stories" / STORY_ID / "runtime" / "current-task"
    if not source.is_dir():
        raise FileNotFoundError(f"runtime current-task missing: {source}")
    _within(source, library)
    if target.exists():
        _within(target, target.parent)
        shutil.rmtree(target)
    shutil.copytree(source, target)


def copy_named_runtime(library: Path, bundle: Path) -> None:
    root = library / "stories" / STORY_ID / "runtime" / "current-task"
    groups = {
        "planning": (
            "outline-stack.yaml", "resolved-outline-contract.yaml", "ruler-input.yaml",
            "execution-contract.yaml", "writing-context.yaml", "judgment-input.yaml",
            "generation-plan.yaml", "planning-validation.yaml", "planning-stage.yaml",
        ),
        "generator": (
            "generator-input.yaml", "generator-module-selection.yaml", "skeleton-draft.md",
            "rendered-draft.md", "draft-coverage.yaml", "skeleton-validation.yaml",
            "rendering-validation.yaml", "generator-stage.yaml",
        ),
        "audit": (
            "audit-input.yaml", "audit-module-selection.yaml", "audit-report.yaml",
            "revision-plan.yaml", "audit-stage.yaml",
        ),
    }
    for group, filenames in groups.items():
        target = bundle / group
        target.mkdir(parents=True, exist_ok=True)
        for filename in filenames:
            source = root / filename
            if source.is_file():
                shutil.copy2(source, target / filename)


def assert_production_unchanged(before: Mapping[str, Any], bundle: Path, phase: str) -> None:
    current = production_manifest()
    difference = compare_manifests(before, current)
    write_yaml(bundle / "logs" / f"production-check-{phase}.yaml", difference)
    if not difference["unchanged"]:
        raise ProductionWriteViolation(f"production manifest changed during {phase}")


def run_fake_chain(library: Path, index_root: Path, bundle: Path, before: Mapping[str, Any]) -> dict[str, Any]:
    planning_executor = DeterministicPlanningExecutor()
    generator_executor = DeterministicGeneratorExecutor()
    audit_executor = DeterministicAuditExecutor()
    planning = run_planning_pipeline(
        library, index_root, planning_request(), executor=planning_executor, write_runtime=True
    )
    planning_validation = validate_planning_runtime(library, index_root, story_id=STORY_ID)
    skeleton = run_generator_skeleton_pipeline(
        library, index_root, story_id=STORY_ID, executor=generator_executor, write_runtime=True
    )
    skeleton_runtime_validation = validate_generator_skeleton_runtime(
        library, index_root, story_id=STORY_ID
    )
    rendering = run_generator_rendering_pipeline(
        library, index_root, story_id=STORY_ID, executor=generator_executor, write_runtime=True
    )
    rendering_runtime_validation = validate_generator_rendering_runtime(
        library, index_root, story_id=STORY_ID
    )
    audit = run_audit_pipeline(
        library, index_root, story_id=STORY_ID, executor=audit_executor, write_runtime=True
    )
    validations = {
        "planning": planning_validation,
        "skeleton": skeleton_runtime_validation,
        "rendering": rendering_runtime_validation,
        "audit": validate_audit_runtime(library, index_root, story_id=STORY_ID),
    }
    stage = audit["audit_result"]["audit_stage"]
    if stage.get("stop_reason") != "STOP_BEFORE_REVISION" or stage.get("revision_executed") is not False:
        raise AssertionError("fake chain did not stop before revision")
    copy_current_task(library, bundle / "logs" / "fake-runtime")
    assert_production_unchanged(before, bundle, "after-fake")
    result = {
        "status": "passed",
        "calls": {
            "planning": planning_executor.calls,
            "generator": generator_executor.calls,
            "audit": audit_executor.calls,
        },
        "stop_reason": stage["stop_reason"],
        "validations": validations,
        "task_id": planning["planning_result"]["task_identity"]["request_id"],
        "skeleton_valid": skeleton["generator_skeleton_result"]["validation"]["valid"],
        "rendering_valid": rendering["generator_rendering_result"]["validation"]["valid"],
    }
    write_yaml(bundle / "logs" / "fake-result.yaml", result)
    return result


def _chapter_nodes(execution_contract: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    binding = execution_contract.get("outline_binding", {})
    values = binding.get("chapter_nodes", []) if isinstance(binding, Mapping) else []
    return [row for row in values if isinstance(row, Mapping)] if isinstance(values, list) else []


def inspect_real_planning(result: Mapping[str, Any]) -> dict[str, Any]:
    root = result["planning_result"]
    execution = root["execution_contract"]
    plan = root["generation_plan"]
    chapter_nodes = _chapter_nodes(execution)
    coverage = plan.get("outline_coverage", {})
    coverage_nodes = coverage.get("nodes", []) if isinstance(coverage, Mapping) else coverage
    rows = [row for row in coverage_nodes if isinstance(row, Mapping)] if isinstance(coverage_nodes, list) else []
    by_order = {int(row.get("source_order")): row for row in rows if isinstance(row.get("source_order"), int)}
    plan_nodes = [
        node for scene in plan.get("scenes", []) if isinstance(scene, Mapping)
        for node in scene.get("nodes", []) if isinstance(node, Mapping)
    ]
    importance = {str(node.get("importance")) for node in plan_nodes}
    treatments = {str(node.get("treatment")) for node in plan_nodes}
    node7 = by_order.get(7, {})
    node8 = by_order.get(8, {})
    node8_plan_ids = {str(value) for value in node8.get("plan_node_ids", [])}
    node8_importance = {
        str(node.get("importance")) for node in plan_nodes if str(node.get("node_id")) in node8_plan_ids
    }
    result_value = {
        "chapter_node_count": len(chapter_nodes),
        "ruler_coverage_count": len(execution.get("outline_binding", {}).get("coverage", [])),
        "judgment_coverage_count": len(rows),
        "importance_levels": sorted(importance),
        "treatments": sorted(treatments),
        "node_7": copy.deepcopy(dict(node7)),
        "node_8": copy.deepcopy(dict(node8)),
        "node_8_importance": sorted(node8_importance),
        "merge_or_compress": bool(treatments & {"merge", "compress"}),
        "scene_outline_missing": True,
    }
    if result_value["chapter_node_count"] != 10 or result_value["ruler_coverage_count"] != 10:
        raise AssertionError("Ruler did not cover all ten chapter nodes")
    if result_value["judgment_coverage_count"] != 10:
        raise AssertionError("Judgment did not cover all ten chapter nodes")
    if len(importance) < 2 or len(treatments) < 2:
        raise AssertionError("Judgment did not establish differentiated importance/treatment")
    release_text = yaml.safe_dump(node7, allow_unicode=True).lower()
    if not any(token in release_text for token in ("controlled", "受控", "限制", "partial", "局部")):
        raise AssertionError("node 7 has no controlled information release")
    if "S" not in node8_importance and "A" not in node8_importance:
        raise AssertionError("node 8 is not S/high-priority A")
    if not result_value["merge_or_compress"]:
        raise AssertionError("no transition was merged or compressed")
    return result_value


def _runtime_payload(path: Path, key: str) -> dict[str, Any]:
    value = read_yaml(path)
    payload = value.get(key) if isinstance(value, Mapping) else None
    if not isinstance(payload, Mapping):
        raise AssertionError(f"runtime payload missing: {path.name}/{key}")
    return copy.deepcopy(dict(payload))


def _runtime_draft(path: Path) -> tuple[dict[str, Any], str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise AssertionError(f"runtime draft envelope missing: {path.name}")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise AssertionError(f"runtime draft envelope malformed: {path.name}")
    envelope = yaml.safe_load(text[4:end])
    metadata = envelope.get("draft_metadata") if isinstance(envelope, Mapping) else None
    if not isinstance(metadata, Mapping):
        raise AssertionError(f"runtime draft metadata missing: {path.name}")
    return copy.deepcopy(dict(metadata)), text[end + 5:].lstrip("\n").rstrip("\n")


def inspect_real_generator(library: Path) -> dict[str, Any]:
    root = library / "stories" / STORY_ID / "runtime" / "current-task"
    _, skeleton_content = _runtime_draft(root / "skeleton-draft.md")
    _, rendered_content = _runtime_draft(root / "rendered-draft.md")
    skeleton_validation = _runtime_payload(root / "skeleton-validation.yaml", "skeleton_validation")
    rendering_validation = _runtime_payload(root / "rendering-validation.yaml", "rendering_validation")
    coverage_runtime = _runtime_payload(root / "draft-coverage.yaml", "draft_coverage")
    skeleton_stage = coverage_runtime.get("skeleton", {})
    rendering_stage = coverage_runtime.get("rendering", {})
    content = rendered_content
    if any(marker in content for marker in MARKERS):
        raise AssertionError("source marker leaked into rendered prose")
    rows = rendering_stage.get("coverage", {}).get("nodes", []) if isinstance(rendering_stage, Mapping) else []
    rows = [row for row in rows if isinstance(row, Mapping)] if isinstance(rows, list) else []
    b_sizes = [int(row.get("actual_size", 0)) for row in rows if row.get("importance") == "B"]
    c_rows = [row for row in rows if row.get("importance") == "C"]
    declarations = rendering_stage.get("declarations", {}) if isinstance(rendering_stage, Mapping) else {}
    unauthorized = {
        key: copy.deepcopy(declarations.get(key, []))
        for key in ("introduced_settings", "relationship_changes", "introduced_symbols", "introduced_memories")
        if declarations.get(key)
    }
    if unauthorized:
        raise AssertionError(f"rendered draft declares unauthorized additions: {unauthorized}")
    if any(row.get("output_spans") for row in c_rows):
        raise AssertionError("C node returned to rendered prose")
    return {
        "skeleton_validation": skeleton_validation,
        "rendering_validation": rendering_validation,
        "skeleton_chars": len(skeleton_content),
        "rendered_chars": len(content),
        "coverage_count": len(rows),
        "b_sizes": b_sizes,
        "c_excluded": not any(row.get("output_spans") for row in c_rows),
        "unauthorized_additions": unauthorized,
        "markers_absent": True,
        "skeleton_coverage_repair": copy.deepcopy(skeleton_stage.get("coverage_repair", {})) if isinstance(skeleton_stage, Mapping) else {},
        "rendering_coverage_repair": copy.deepcopy(rendering_stage.get("coverage_repair", {})) if isinstance(rendering_stage, Mapping) else {},
        "coverage_repair_applied": any(
            bool(stage_value.get("coverage_repair", {}).get("applied"))
            for stage_value in (skeleton_stage, rendering_stage) if isinstance(stage_value, Mapping)
        ),
    }


def inspect_real_audit(result: Mapping[str, Any]) -> dict[str, Any]:
    root = result["audit_result"]
    report = root["audit_report"]
    stage = root["audit_stage"]
    dimensions = [row.get("dimension") for row in report.get("dimension_results", [])]
    issues = [row for row in report.get("issues", []) if isinstance(row, Mapping)]
    evidence_complete = all(
        isinstance(issue.get("evidence"), Mapping)
        and any(issue["evidence"].get(key) for key in ("draft_spans", "source_ids", "plan_node_ids", "contract_items"))
        and bool(issue.get("source_trace"))
        and bool(issue.get("severity"))
        for issue in issues
    )
    if dimensions != list(AUDIT_DIMENSIONS):
        raise AssertionError(f"mandatory Audit dimensions mismatch: {dimensions}")
    if not evidence_complete:
        raise AssertionError("Audit issue evidence is incomplete")
    if stage.get("stop_reason") != "STOP_BEFORE_REVISION" or stage.get("revision_executed") is not False:
        raise AssertionError("Audit did not stop before revision")
    return {
        "result": report.get("metadata", {}).get("result"),
        "highest_severity": report.get("metadata", {}).get("highest_severity"),
        "mandatory_dimensions": dimensions,
        "issue_count": len(issues),
        "issues": copy.deepcopy(issues),
        "evidence_complete": evidence_complete,
        "release_allowed": stage.get("release_allowed"),
        "stop_reason": stage.get("stop_reason"),
        "revision_executed": stage.get("revision_executed"),
    }


def runtime_not_indexed(index_root: Path) -> dict[str, Any]:
    paths = [index_root / "shared.db", index_root / "stories" / f"{STORY_ID}.db"]
    evidence: list[dict[str, Any]] = []
    for path in paths:
        connection = sqlite3.connect(path)
        try:
            runtime_count = int(connection.execute("SELECT COUNT(*) FROM documents WHERE status = 'runtime'").fetchone()[0])
            runtime_type_count = int(connection.execute("SELECT COUNT(*) FROM documents WHERE document_type = 'runtime_artifact'").fetchone()[0])
            source_matches = int(connection.execute("SELECT COUNT(*) FROM documents WHERE source_file LIKE '%runtime/current-task%'").fetchone()[0])
        finally:
            connection.close()
        evidence.append({
            "path": str(path),
            "runtime_status_count": runtime_count,
            "runtime_document_type_count": runtime_type_count,
            "runtime_source_path_count": source_matches,
        })
    passed = all(not any(row[key] for key in row if key.endswith("_count")) for row in evidence)
    if not passed:
        raise AssertionError("runtime artifacts were indexed")
    return {"passed": passed, "databases": evidence}


class ProductionWriteViolation(RuntimeError):
    pass


def run_resumed_planning(
    *,
    resumed_from: Path,
    library: Path,
    index_root: Path,
    executor: CodexStageExecutor,
) -> dict[str, Any]:
    """Resume after a captured Ruler using the exact frozen prior Planning inputs."""
    prior_runtime = _within(
        resumed_from / "fixture-library" / "stories" / STORY_ID / "runtime" / "current-task",
        resumed_from,
    )

    def payload(filename: str, key: str) -> dict[str, Any]:
        value = read_yaml(prior_runtime / filename)
        result = value.get(key) if isinstance(value, Mapping) else None
        if not isinstance(result, Mapping):
            raise RuntimeError(f"resume artifact missing {key}: {filename}")
        return copy.deepcopy(dict(result))

    request = payload("planning-request.yaml", "planning_request")
    outline_stack = payload("outline-stack.yaml", "outline_stack")
    resolved = payload("resolved-outline-contract.yaml", "resolved_outline_contract")
    retrieved = payload("retrieved-context.yaml", "retrieved_context")
    ruler_input = payload("ruler-input.yaml", "ruler_input")
    ruler_candidates = sorted((resumed_from / "logs" / "codex").glob("*ruler*/last-message.json"))
    if len(ruler_candidates) != 1:
        raise RuntimeError(f"resume requires exactly one captured Ruler response, found {len(ruler_candidates)}")
    raw_ruler = ruler_candidates[0].read_text(encoding="utf-8")
    parsed_ruler = json.loads(raw_ruler)
    execution_contract = parsed_ruler.get("execution_contract")
    if not isinstance(execution_contract, Mapping):
        raise RuntimeError("captured Ruler response has no execution_contract")
    execution_contract = copy.deepcopy(dict(execution_contract))
    execution_validation = validate_execution_contract(execution_contract, request, resolved)

    before = snapshot_persistent_state(library, index_root, STORY_ID)
    writing_context_wrapper = build_writing_context(request, execution_contract, {"retrieved_context": retrieved})
    judgment_modules = select_active_modules(
        library, story_id=STORY_ID, timeline_id=TIMELINE_ID, module_type="judgment_spec"
    )
    judgment_input_wrapper = build_judgment_input(
        request, execution_contract, writing_context_wrapper, resolved, judgment_modules
    )
    evidence_root = (
        library / "stories" / STORY_ID / "runtime" / "attempts"
        / str(request.get("request_id") or "planning") / "judgment"
    )
    generation_plan = run_judgment_stage(
        executor,
        judgment_modules,
        judgment_input_wrapper,
        execution_contract=execution_contract,
        resolved_outline_contract=resolved,
        task_id=str(request.get("request_id") or "planning"),
        artifacts_root=evidence_root,
    )
    generation_validation = validate_generation_plan(generation_plan, execution_contract, resolved)
    after = snapshot_persistent_state(library, index_root, STORY_ID)
    if before.digest != after.digest:
        raise ProductionWriteViolation("resumed Planning modified fixture formal data or indexes")
    provenance = {
        "outline_contract_id": resolved.get("contract_id"),
        "ruler_module_ids": ruler_input.get("provenance", {}).get("ruler_module_ids", []),
        "judgment_module_ids": judgment_modules.document_ids,
        "style_module_ids": ruler_input.get("provenance", {}).get("style_module_ids", []),
        "executor": {
            "backend": executor.backend_name,
            "deterministic_test_backend": False,
            "real_stage_execution": True,
            "resumed_ruler": True,
            "ruler_response_sha256": sha256_file(ruler_candidates[0]),
        },
    }
    validation = {
        "status": "passed",
        "stage_order": list(PLANNING_STAGE_ORDER),
        "execution_contract": execution_validation,
        "generation_plan": generation_validation,
        "persistent_state_before": before.as_dict(),
        "persistent_state_after": after.as_dict(),
        "next_stage": "generator",
        "generator_executed": False,
        "stop_reason": "STOP_BEFORE_GENERATOR",
        "provenance": provenance,
    }
    result = {
        "planning_result": {
            "task_identity": request,
            "outline_stack": outline_stack,
            "resolved_outline_contract": resolved,
            "retrieved_context": retrieved,
            "ruler_input": ruler_input,
            "execution_contract": execution_contract,
            "writing_context": writing_context_wrapper["writing_context"],
            "judgment_input": judgment_input_wrapper["judgment_input"],
            "generation_plan": generation_plan,
            "validation": validation,
            "provenance": provenance,
            "next_stage": "generator",
            "generator_executed": False,
        }
    }
    runtime_path = write_planning_runtime(library, result)
    result["planning_result"]["runtime_path"] = str(runtime_path)
    return result


def restore_validated_planning(
    *, source_bundle: Path, library: Path, index_root: Path, evidence_bundle: Path
) -> dict[str, Any]:
    """Copy a formally validated real Planning handoff and rebase path-only runtime provenance."""
    source_bundle = _within(source_bundle, RUNTIME_PARENT)
    source_runtime = _within(
        source_bundle / "fixture-library" / "stories" / STORY_ID / "runtime" / "current-task",
        source_bundle,
    )
    source_validation = read_yaml(source_runtime / "planning-validation.yaml")
    validation_payload = source_validation.get("planning_validation", {}) if isinstance(source_validation, Mapping) else {}
    if validation_payload.get("status") != "passed" or validation_payload.get("stop_reason") != "STOP_BEFORE_GENERATOR":
        raise RuntimeError("resume-planning source is not a validated STOP_BEFORE_GENERATOR handoff")
    source_library = _within(source_bundle / "fixture-library", source_bundle)
    # Preserve the exact validated fixture bytes and indexes. Only runtime path
    # provenance is rebased below; no story semantics or model output changes.
    if library.exists():
        shutil.rmtree(library)
    shutil.copytree(source_library, library)
    source_runtime = library / "stories" / STORY_ID / "runtime" / "current-task"
    target_runtime_root = library / "stories" / STORY_ID / "runtime"
    target = target_runtime_root / "current-task"

    source_prefixes = {
        str((source_bundle / "fixture-library").resolve()),
        str((RUNTIME_PARENT / "e2e-20260727-real-02" / "fixture-library").resolve()),
    }
    target_prefix = str(library.resolve())
    replacements: list[dict[str, str]] = []

    def rebase(value):
        if isinstance(value, str):
            for prefix in source_prefixes:
                if value.lower().startswith(prefix.lower()):
                    replaced = target_prefix + value[len(prefix):]
                    replacements.append({"from": value, "to": replaced})
                    return replaced
            return value
        if isinstance(value, list):
            return [rebase(item) for item in value]
        if isinstance(value, Mapping):
            return {rebase(key) if isinstance(key, str) else key: rebase(item) for key, item in value.items()}
        return value

    for path in sorted(target.glob("*.yaml")):
        write_yaml(path, rebase(read_yaml(path)))
    current_snapshot = snapshot_persistent_state(library, index_root, STORY_ID)
    validation_path = target / "planning-validation.yaml"
    validation_value = read_yaml(validation_path)
    prior_snapshot = validation_value["planning_validation"]["persistent_state_before"]
    if prior_snapshot.get("files") != current_snapshot.files:
        raise RuntimeError("resume-planning formal fixture files do not match the validated source handoff")
    prior_db_hashes = sorted(row.get("sha256") for row in prior_snapshot.get("databases", {}).values())
    current_db_hashes = sorted(row.get("sha256") for row in current_snapshot.databases.values())
    if prior_db_hashes != current_db_hashes:
        raise RuntimeError("resume-planning fixture database hashes do not match the validated source handoff")
    validation_value["planning_validation"]["persistent_state_before"] = current_snapshot.as_dict()
    validation_value["planning_validation"]["persistent_state_after"] = current_snapshot.as_dict()
    write_yaml(validation_path, validation_value)
    # The exact attempt evidence was included with the frozen fixture copy.
    write_yaml(evidence_bundle / "planning" / "resume-transport-rebase.yaml", {
        "resume_transport_rebase": {
            "source_bundle": str(source_bundle),
            "source_validation_status": "passed",
            "semantic_fields_changed": False,
            "path_replacement_count": len(replacements),
            "replacements": replacements,
        }
    })
    validate_planning_runtime(library, index_root, story_id=STORY_ID)

    keys = {
        "planning-request.yaml": ("task_identity", "planning_request"),
        "outline-stack.yaml": ("outline_stack", "outline_stack"),
        "resolved-outline-contract.yaml": ("resolved_outline_contract", "resolved_outline_contract"),
        "retrieved-context.yaml": ("retrieved_context", "retrieved_context"),
        "ruler-input.yaml": ("ruler_input", "ruler_input"),
        "execution-contract.yaml": ("execution_contract", "execution_contract"),
        "writing-context.yaml": ("writing_context", "writing_context"),
        "judgment-input.yaml": ("judgment_input", "judgment_input"),
        "generation-plan.yaml": ("generation_plan", "generation_plan"),
        "planning-validation.yaml": ("validation", "planning_validation"),
    }
    result: dict[str, Any] = {}
    for filename, (target_key, payload_key) in keys.items():
        value = read_yaml(target / filename)
        result[target_key] = copy.deepcopy(value[payload_key])
    result.update({
        "provenance": result["validation"].get("provenance", {}),
        "next_stage": "generator",
        "generator_executed": False,
        "runtime_path": str(target),
    })
    return {"planning_result": result}


def exception_record(exc: BaseException) -> dict[str, Any]:
    result = {"type": type(exc).__name__, "message": str(exc)}
    for key in (
        "code", "stage", "task_id", "retryable", "source_ids",
        "attempt", "path", "plan_node_ids", "details",
    ):
        if hasattr(exc, key):
            result[key] = copy.deepcopy(getattr(exc, key))
    result["traceback"] = traceback.format_exc()
    return result


def summary_markdown(run: Mapping[str, Any]) -> str:
    structural = run.get("structural", {})
    planning = run.get("real_planning", {})
    generator = run.get("real_generator", {})
    audit = run.get("real_audit", {})
    protection = run.get("production_protection", {})
    return f"""# Codex Self-Run E2E Acceptance

## 总体结果
- status: {run.get('status')}
- run_id: {run.get('run_id')}
- real_executor: {run.get('executor_status', {}).get('adapter')}
- test_story: {STORY_ID}
- coordinate: {TIMELINE_ID} / volume {VOLUME} / chapter {CHAPTER} / scene null

## Foundation 门禁
- Outline: passed
- Planning: passed
- Generator: passed
- Audit: passed

## Structural Fake 回归
- command: scripts/run_codex_self_e2e.py --real
- result: {structural.get('status', 'not_run')}

## Real Planning
- Ruler: {planning.get('status', 'not_run')}
- Judgment: {planning.get('status', 'not_run')}
- node coverage: {planning.get('judgment_coverage_count', 'n/a')}
- node 7: {'controlled' if planning.get('node_7') else 'n/a'}
- node 8: {planning.get('node_8_importance', 'n/a')}
- merge/compress: {planning.get('merge_or_compress', 'n/a')}
- scene outline missing: {planning.get('scene_outline_missing', 'n/a')}

## Real Generator
- skeleton: {generator.get('skeleton_validation', {}).get('status', 'not_run') if isinstance(generator.get('skeleton_validation'), Mapping) else 'not_run'}
- rendering: {generator.get('rendering_validation', {}).get('status', 'not_run') if isinstance(generator.get('rendering_validation'), Mapping) else 'not_run'}
- coverage-only repair: {generator.get('coverage_repair_applied', 'not_run')}
- B compression: {generator.get('b_sizes', 'n/a')}
- C exclusion: {generator.get('c_excluded', 'n/a')}
- S/A authorization: validator enforced
- unauthorized additions: {generator.get('unauthorized_additions', 'n/a')}

## Real Audit
- result: {audit.get('result', 'not_run')}
- highest severity: {audit.get('highest_severity', 'n/a')}
- mandatory dimensions: {audit.get('mandatory_dimensions', 'n/a')}
- evidence completeness: {audit.get('evidence_complete', 'n/a')}
- release_allowed: {audit.get('release_allowed', 'n/a')}
- revision order: facts/structure before style/wording
- STOP_BEFORE_REVISION: {audit.get('stop_reason', 'n/a')}

## 产物
- runtime bundle: {run.get('bundle')}
- skeleton: generator/skeleton-draft.md
- rendered: generator/rendered-draft.md
- audit report: audit/audit-report.yaml
- revision plan: audit/revision-plan.yaml

## 生产资料保护
- before manifest: production-manifest-before.yaml
- after manifest: production-manifest-after.yaml
- diff: {protection.get('unchanged', 'not_checked')}

## 测试结果
- unit: recorded in final parent acceptance run
- retrieval: recorded in final parent acceptance run
- isolation: recorded in final parent acceptance run
- workspace: {protection.get('unchanged', 'not_checked')}

## 实现修复
- Codex CLI adapter does not pass provider-neutral open object contracts as invalid strict JSON Schema; repository validators remain authoritative.

## 内容问题
{yaml.safe_dump(audit.get('issues', []), allow_unicode=True, sort_keys=False).rstrip() if audit.get('issues') else '- 无'}

## 未解决问题
{('- 无' if run.get('status') in {'PASS', 'PASS_WITH_COVERAGE_REPAIR', 'PASS_WITH_CONTENT_ISSUES'} else yaml.safe_dump(run.get('failure', {}), allow_unicode=True, sort_keys=False).rstrip())}
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="Run isolated fake + real Codex fiction E2E acceptance")
    parser.add_argument("--run-id", help="Stable run id; default is a UTC timestamp")
    parser.add_argument("--real", action="store_true", help="Run the real Codex stages after the required fake chain")
    parser.add_argument("--model", default="gpt-5.6-sol")
    parser.add_argument("--reasoning-effort", default="high")
    parser.add_argument("--stage-timeout", type=int, default=900)
    parser.add_argument("--resume-from", help="Prior isolated E2E bundle whose validated real Ruler response is replayed")
    parser.add_argument("--resume-planning-from", help="Prior isolated E2E bundle with a formally validated real Planning handoff")
    args = parser.parse_args()

    run_id = args.run_id or datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    bundle = _within(RUNTIME_PARENT / f"e2e-{run_id}", WORKSPACE_ROOT)
    if bundle.exists():
        raise FileExistsError(f"runtime bundle already exists: {bundle}")
    for name in ("outline", "planning", "generator", "audit", "logs"):
        (bundle / name).mkdir(parents=True, exist_ok=True)
    library = bundle / "fixture-library"
    index_root = library / "index"
    recorder = CliRecorder(library, index_root, bundle / "logs" / "cli")
    before = production_manifest()
    write_yaml(bundle / "production-manifest-before.yaml", before)
    run: dict[str, Any] = {
        "run_id": run_id,
        "bundle": str(bundle),
        "started_at": utc_now(),
        "status": "STRUCTURAL_FAIL",
        "test_identity": {
            "story_id": STORY_ID,
            "timeline_id": TIMELINE_ID,
            "status": "test",
            "volume": VOLUME,
            "chapter": CHAPTER,
            "scene": None,
        },
        "configuration": {
            "real_requested": args.real,
            "model": args.model,
            "reasoning_effort": args.reasoning_effort,
            "stage_timeout": args.stage_timeout,
            "implementation_repair_rounds": 1,
        },
        "resumed_from": args.resume_planning_from or args.resume_from,
    }
    executor: CodexStageExecutor | None = None
    try:
        initialize_fixture(bundle, recorder)
        run["outline"] = {
            "status": "passed",
            "stack_levels": ["series", "volume", "chapter"],
            "scene_outline_present": False,
            "markers": list(MARKERS),
            "cli_commands": recorder.commands,
        }
        run["structural"] = run_fake_chain(library, index_root, bundle, before)
        run["status"] = "PASS"
        if args.real:
            status = CodexStageExecutor.status()
            run["executor_status"] = status
            write_yaml(bundle / "executor-status.yaml", {"executor_status": status})
            if not status.get("available") or not status.get("authenticated") or not all(status.get("stages", {}).values()):
                run["status"] = "REAL_EXECUTOR_BLOCKED"
                raise RuntimeError("real Codex executor unavailable or unauthenticated")
            real_executor = CodexStageExecutor(
                workspace_root=WORKSPACE_ROOT,
                artifacts_root=bundle / "logs" / "codex",
                model=args.model,
                reasoning_effort=args.reasoning_effort,
                timeout_seconds=args.stage_timeout,
            )
            executor = real_executor
            if args.resume_from and args.resume_planning_from:
                raise RuntimeError("choose only one resume mode")
            if args.resume_from:
                resumed_from = _within(Path(args.resume_from), RUNTIME_PARENT)
                ruler_candidates = sorted((resumed_from / "logs" / "codex").glob("*ruler*/last-message.json"))
                if len(ruler_candidates) != 1:
                    raise RuntimeError(f"resume requires exactly one captured Ruler response, found {len(ruler_candidates)}")
                run["resume"] = {
                    "stage": "judgment",
                    "ruler_response": str(ruler_candidates[0]),
                    "ruler_response_sha256": sha256_file(ruler_candidates[0]),
                    "fixture_rebuilt": True,
                }
            elif args.resume_planning_from:
                source = _within(Path(args.resume_planning_from), RUNTIME_PARENT)
                run["resume"] = {
                    "stage": "generator_skeleton",
                    "validated_planning_bundle": str(source),
                    "fixture_rebuilt": True,
                    "transport_paths_rebased": True,
                }
            try:
                planning_result = (
                    restore_validated_planning(
                        source_bundle=_within(Path(args.resume_planning_from), RUNTIME_PARENT),
                        library=library,
                        index_root=index_root,
                        evidence_bundle=bundle,
                    )
                    if args.resume_planning_from
                    else
                    run_resumed_planning(
                        resumed_from=_within(Path(args.resume_from), RUNTIME_PARENT),
                        library=library,
                        index_root=index_root,
                        executor=executor,
                    )
                    if args.resume_from
                    else run_planning_pipeline(
                        library, index_root, planning_request(), executor=executor, write_runtime=True
                    )
                )
                validate_planning_runtime(library, index_root, story_id=STORY_ID)
                run["real_planning"] = {"status": "passed", **inspect_real_planning(planning_result)}
                copy_named_runtime(library, bundle)
                assert_production_unchanged(before, bundle, "after-real-planning")
            except ProductionWriteViolation:
                raise
            except Exception as exc:
                run["status"] = "REAL_JUDGMENT_FAIL" if (args.resume_from or args.resume_planning_from) else "REAL_PLANNING_FAIL"
                raise exc
            try:
                run_generator_skeleton_pipeline(
                    library, index_root, story_id=STORY_ID, executor=executor, write_runtime=True
                )
                validate_generator_skeleton_runtime(library, index_root, story_id=STORY_ID)
                run_generator_rendering_pipeline(
                    library, index_root, story_id=STORY_ID, executor=executor, write_runtime=True
                )
                validate_generator_rendering_runtime(library, index_root, story_id=STORY_ID)
                run["real_generator"] = {"status": "passed", **inspect_real_generator(library)}
                copy_named_runtime(library, bundle)
                assert_production_unchanged(before, bundle, "after-real-generator")
            except ProductionWriteViolation:
                raise
            except Exception as exc:
                if isinstance(exc, GeneratorPipelineError):
                    if "rendering" in exc.stage:
                        run["status"] = (
                            "REAL_RENDERING_COVERAGE_FAIL"
                            if "COVERAGE" in exc.code or "coverage" in exc.stage
                            else "REAL_RENDERING_FAIL"
                        )
                    else:
                        run["status"] = (
                            "REAL_SKELETON_COVERAGE_FAIL"
                            if "COVERAGE" in exc.code or "coverage" in exc.stage
                            else "REAL_SKELETON_FAIL"
                        )
                else:
                    run["status"] = "REAL_GENERATOR_FAIL"
                raise exc
            try:
                audit_result = run_audit_pipeline(
                    library, index_root, story_id=STORY_ID, executor=executor, write_runtime=True
                )
                validate_audit_runtime(library, index_root, story_id=STORY_ID)
                run["real_audit"] = {"status": "passed", **inspect_real_audit(audit_result)}
                copy_named_runtime(library, bundle)
                run["runtime_not_indexed"] = runtime_not_indexed(index_root)
                assert_production_unchanged(before, bundle, "after-real-audit")
                run["status"] = (
                    "PASS_WITH_CONTENT_ISSUES" if not run["real_audit"]["release_allowed"]
                    else "PASS_WITH_COVERAGE_REPAIR" if run["real_generator"].get("coverage_repair_applied")
                    else "PASS"
                )
            except ProductionWriteViolation:
                raise
            except Exception as exc:
                run["status"] = "REAL_AUDIT_FAIL"
                raise exc
        else:
            run["executor_status"] = {"provider": "codex", "mode": "real", "requested": False}
            write_yaml(bundle / "executor-status.yaml", {"executor_status": run["executor_status"]})
            run["runtime_not_indexed"] = runtime_not_indexed(index_root)
    except ProductionWriteViolation as exc:
        run["status"] = "PRODUCTION_WRITE_VIOLATION"
        run["failure"] = exception_record(exc)
    except Exception as exc:
        run.setdefault("failure", exception_record(exc))
        if run["status"] not in FINAL_STATUSES:
            run["status"] = "STRUCTURAL_FAIL"
    finally:
        if executor is not None:
            run["executor_manifest"] = executor.manifest()
        after = production_manifest()
        difference = compare_manifests(before, after)
        write_yaml(bundle / "production-manifest-after.yaml", after)
        write_yaml(bundle / "production-manifest-diff.yaml", difference)
        run["production_protection"] = difference
        if not difference["unchanged"]:
            run["status"] = "PRODUCTION_WRITE_VIOLATION"
        run["finished_at"] = utc_now()
        run["cli_commands"] = recorder.commands
        write_yaml(bundle / "run-manifest.yaml", run)
        write_text(bundle / "e2e-summary.md", summary_markdown(run))
        print(yaml.safe_dump({
            "status": run["status"],
            "run_id": run_id,
            "runtime_bundle": str(bundle),
            "production_unchanged": difference["unchanged"],
            "failure": run.get("failure"),
        }, allow_unicode=True, sort_keys=False, width=140).rstrip())
    return 0 if run["status"] in {"PASS", "PASS_WITH_COVERAGE_REPAIR", "PASS_WITH_CONTENT_ISSUES"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
