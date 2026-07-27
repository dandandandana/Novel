from __future__ import annotations

import copy
import hashlib
import sys
import tempfile
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from novel_rag.documents import registered_story_ids
from novel_rag.generator import (
    GENERATOR_RUNTIME_FILES,
    GeneratorPipelineError,
    _stable_hash,
    run_generator_rendering_pipeline,
    run_generator_skeleton_pipeline,
    run_rendering_stage,
    run_skeleton_stage,
    select_generator_specs,
    validate_rendering,
    validate_skeleton,
)
from novel_rag.generator_coverage import coverage_contract_payload
from novel_rag.index import SqliteIndex, rebuild_isolated_indexes
from novel_rag.layout import shared_index_path, story_index_path
from novel_rag.service import load_valid_documents
from tests.generator_support import (
    DeterministicGeneratorExecutor,
    _generator_document,
    build_generator_fixture_context,
    initialize_generator_library,
    prepare_generator_runtime,
)
from tests.planning_support import rebuild_fixture_indexes, write_yaml


STORY = "outline-pipeline-fixture"
PROTECTED_DIRS = ("canon", "history", "outline", "character-state", "world-state")


def manifest(paths: list[Path]) -> str:
    rows: list[tuple[str, int, str]] = []
    for root in paths:
        if root.is_file():
            rows.append((str(root), root.stat().st_size, hashlib.sha256(root.read_bytes()).hexdigest()))
        elif root.is_dir():
            for path in sorted(root.rglob("*")):
                if path.is_file():
                    rows.append((str(path), path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest()))
    return _stable_hash(rows)


def expect_error(code: str, call) -> None:
    try:
        call()
    except GeneratorPipelineError as exc:
        if exc.code != code:
            raise AssertionError(f"expected {code}, got {exc.code}: {exc.details}") from exc
        return
    raise AssertionError(f"expected {code}, but call succeeded")


def main() -> None:
    production_library = ROOT / "novel-rag"
    production_index = production_library / "index"
    production_story = production_library / "stories/overturned-world-fujimaru"
    protected = [production_story / value for value in PROTECTED_DIRS]
    protected.extend((production_index / "shared.db", production_index / "stories/overturned-world-fujimaru.db"))
    production_before = manifest(protected)
    results: list[str] = []

    temp_parent = ROOT / ".test-tmp"
    temp_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="generator-foundation-", dir=temp_parent) as temp_name:
        root = Path(temp_name) / "library"
        index, handoff, modules, _, wrapper = build_generator_fixture_context(root)
        generator_input = wrapper["generator_input"]

        indexed_specs = SqliteIndex(shared_index_path(index)).filter_documents(
            "__shared__", "global", document_type="generator_spec", statuses=["active"]
        )
        if len(indexed_specs) != 7:
            raise AssertionError("1. Global Specs were not indexed")
        results.append("1. Global Specs 可检索: PASS")

        deprecated = _generator_document("generator-dialogue")
        deprecated["metadata"].update({"document_id": "generator-dialogue-old-v0.9", "version": "0.9", "status": "deprecated"})
        write_yaml(root / "shared/generator/deprecated/generator-dialogue-old-v0.9.yaml", deprecated)
        selected = select_generator_specs(
            root, index, story_id=STORY, timeline_id="main", task_type="chapter_generation", scene_types=["dialogue"]
        )
        if "generator-dialogue-old-v0.9" in selected.document_ids:
            raise AssertionError("2. deprecated Spec was selected")
        results.append("2. Deprecated 不生效: PASS")

        isolation_root = Path(temp_name) / "isolation"
        isolation_index = initialize_generator_library(isolation_root, stories=("generator-blue", "generator-red"))
        override = _generator_document("generator-dialogue")
        override["metadata"].update({
            "document_id": "generator-dialogue-blue-v1.1", "story_id": "generator-blue",
            "timeline_id": "main", "generator_scope": "story", "task_type": "all",
            "scene_type": "all", "version": "1.1",
        })
        write_yaml(isolation_root / "stories/generator-blue/system-overrides/generator/active/blue.yaml", override)
        map_path = isolation_root / "stories/generator-blue/registry/module-map.yaml"
        module_map = yaml.safe_load(map_path.read_text(encoding="utf-8"))
        next(row for row in module_map["modules"] if row["module_type"] == "generator_spec")["active_versions"].append("generator-dialogue-blue-v1.1")
        write_yaml(map_path, module_map)
        rebuild_fixture_indexes(isolation_root, isolation_index)
        red = select_generator_specs(
            isolation_root, isolation_index, story_id="generator-red", timeline_id="main",
            task_type="chapter_generation", scene_types=["dialogue"],
        )
        if "generator-dialogue-blue-v1.1" in red.document_ids:
            raise AssertionError("3. story override leaked")
        results.append("3. Story override 不串库: PASS")

        missing_execution = copy.deepcopy(generator_input)
        missing_execution.pop("execution_contract")
        from novel_rag.generator import validate_generator_input
        expect_error("GENERATOR_INPUT_INVALID", lambda: validate_generator_input(missing_execution))
        results.append("4. 缺 execution_contract 拒绝: PASS")
        missing_plan = copy.deepcopy(generator_input)
        missing_plan.pop("generation_plan")
        expect_error("GENERATOR_INPUT_INVALID", lambda: validate_generator_input(missing_plan))
        results.append("5. 缺 generation_plan 拒绝: PASS")

        fake = DeterministicGeneratorExecutor()
        skeleton = run_skeleton_stage(fake, modules, wrapper)
        skeleton_report = validate_skeleton(generator_input, skeleton)
        if len(skeleton_report["coverage"]["nodes"]) != 10:
            raise AssertionError("6. skeleton coverage incomplete")
        results.append("6. Skeleton 覆盖全部节点: PASS")
        if not all(row["status"] in {"compressed", "merged"} for row in skeleton_report["coverage"]["nodes"] if row["importance"] == "B"):
            raise AssertionError("7. B node was not compressed")
        results.append("7. B 保持压缩: PASS")

        c_input = copy.deepcopy(generator_input)
        c_node = next(
            node for scene in c_input["generation_plan"]["scenes"] for node in scene["nodes"]
            if node["node_id"] == "plan-node-06"
        )
        c_node.update({"importance": "C", "treatment": "omit", "merge_with": None, "relative_weight": 0})
        c_input["validation_evidence"]["generation_plan_sha256"] = _stable_hash(c_input["generation_plan"])
        c_input["draft_coverage_contract"] = coverage_contract_payload(c_input)
        c_wrapper = {"generator_input": c_input}
        c_skeleton = run_skeleton_stage(DeterministicGeneratorExecutor(), modules, c_wrapper)
        c_report = validate_skeleton(c_input, c_skeleton)
        if next(row for row in c_report["coverage"]["nodes"] if row["plan_node_id"] == "plan-node-06")["status"] != "omitted":
            raise AssertionError("8. C node returned")
        results.append("8. C 不回流: PASS")

        rendered = run_rendering_stage(fake, modules, wrapper, skeleton, skeleton_report)
        rendering_report = validate_rendering(generator_input, skeleton, skeleton_report, rendered)
        s_before = next(row["actual_size"] for row in skeleton_report["coverage"]["nodes"] if row["importance"] == "S")
        s_after = next(row["actual_size"] for row in rendering_report["coverage"]["nodes"] if row["importance"] == "S")
        if s_after <= s_before:
            raise AssertionError("9. S node did not expand")
        results.append("9. S 可展开: PASS")

        unauthorized = run_rendering_stage(
            DeterministicGeneratorExecutor(rendering_mode="unauthorized_a"), modules, wrapper, skeleton, skeleton_report
        )
        expect_error(
            "GENERATOR_UNAUTHORIZED_A_ENHANCEMENT",
            lambda: validate_rendering(generator_input, skeleton, skeleton_report, unauthorized),
        )
        results.append("10. 未授权 A 不强化: PASS")

        split = run_skeleton_stage(DeterministicGeneratorExecutor(skeleton_mode="split_merged"), modules, wrapper)
        expect_error("GENERATOR_NODE_COVERAGE_INCOMPLETE", lambda: validate_skeleton(generator_input, split))
        results.append("11. merged 不拆开: PASS")

        reordered = run_rendering_stage(
            DeterministicGeneratorExecutor(rendering_mode="reorder"), modules, wrapper, skeleton, skeleton_report
        )
        expect_error(
            "GENERATOR_NODE_COVERAGE_INCOMPLETE",
            lambda: validate_rendering(generator_input, skeleton, skeleton_report, reordered),
        )
        results.append("12. Rendering 不改顺序: PASS")

        setting = run_skeleton_stage(DeterministicGeneratorExecutor(skeleton_mode="new_setting"), modules, wrapper)
        expect_error("GENERATOR_UNAUTHORIZED_SETTING", lambda: validate_skeleton(generator_input, setting))
        results.append("13. 不新增重大设定: PASS")
        relationship = run_skeleton_stage(DeterministicGeneratorExecutor(skeleton_mode="relationship_change"), modules, wrapper)
        expect_error("GENERATOR_UNAUTHORIZED_SETTING", lambda: validate_skeleton(generator_input, relationship))
        results.append("14. 不新增关系变化: PASS")
        forbidden = run_skeleton_stage(DeterministicGeneratorExecutor(skeleton_mode="forbidden_reveal"), modules, wrapper)
        expect_error("GENERATOR_FORBIDDEN_REVEAL", lambda: validate_skeleton(generator_input, forbidden))
        results.append("15. forbidden reveal 不出现: PASS")
        average = run_skeleton_stage(DeterministicGeneratorExecutor(skeleton_mode="average"), modules, wrapper)
        expect_error("GENERATOR_AVERAGE_WEIGHTING", lambda: validate_skeleton(generator_input, average))
        results.append("16. 平均用力可检测: PASS")

        missing_real = None
        try:
            run_generator_skeleton_pipeline(root, index, story_id=STORY, executor=None)
        except GeneratorPipelineError as exc:
            missing_real = exc.code
        if missing_real != "GENERATOR_SKELETON_EXECUTION_FAILED":
            raise AssertionError("21. production path did not reject missing real executor")

        runtime_fake = DeterministicGeneratorExecutor()
        run_generator_skeleton_pipeline(root, index, story_id=STORY, executor=runtime_fake, write_runtime=True)
        run_generator_rendering_pipeline(root, index, story_id=STORY, executor=runtime_fake, write_runtime=True)
        runtime_root = root / f"stories/{STORY}/runtime/current-task"
        if not set(GENERATOR_RUNTIME_FILES) <= {path.name for path in runtime_root.iterdir()}:
            raise AssertionError("runtime artifacts incomplete")
        documents, issues = load_valid_documents(root)
        if issues:
            raise AssertionError("\n".join(f"{issue.path}: {issue.message}" for issue in issues))
        rebuild_isolated_indexes(index, documents, registered_story_ids(root))
        story_docs = SqliteIndex(story_index_path(index, STORY)).filter_documents(
            STORY, "main", statuses=["active", "canon", "runtime"]
        )
        if any("runtime/current-task" in row.source_file.replace("\\", "/") for row in story_docs):
            raise AssertionError("17. runtime draft entered index")
        results.append("17. Runtime 不索引: PASS")

        failure_root = Path(temp_name) / "failure"
        failure_index = initialize_generator_library(failure_root)
        prepare_generator_runtime(failure_root)
        failure_executor = DeterministicGeneratorExecutor(skeleton_mode="missing_coverage")
        expect_error(
            "GENERATOR_NODE_COVERAGE_INCOMPLETE",
            lambda: run_generator_skeleton_pipeline(
                failure_root, failure_index, story_id=STORY, executor=failure_executor, write_runtime=True
            ),
        )
        if failure_executor.calls != ["generator_skeleton"]:
            raise AssertionError("18. rendering ran after skeleton failure")
        results.append("18. Skeleton 失败不运行 Rendering: PASS")

        stage = yaml.safe_load((runtime_root / "generator-stage.yaml").read_text(encoding="utf-8"))["generator_stage"]
        if stage.get("stop_reason") != "STOP_BEFORE_AUDIT" or stage.get("audit_executed") is not False:
            raise AssertionError("19. runtime did not stop before Audit")
        results.append("19. STOP_BEFORE_AUDIT: PASS")

        production_after = manifest(protected)
        if production_after != production_before:
            raise AssertionError("20. production manifest changed during verification")
        results.append(f"20. Production manifest 不变: PASS ({production_after})")

        if not runtime_fake.is_test_backend or missing_real != "GENERATOR_SKELETON_EXECUTION_FAILED":
            raise AssertionError("21. fake/real reporting is not separated")
        results.append("21. Fake/Real 分开报告: PASS")

    print("\n".join(results))
    print("Generator Spec 与执行边界完成")
    print("结构化 fake 验收通过")
    print("真实生成语义验收阻塞")


if __name__ == "__main__":
    main()
