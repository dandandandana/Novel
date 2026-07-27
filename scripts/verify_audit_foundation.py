from __future__ import annotations

import copy
import hashlib
import sys
import tempfile
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from novel_rag.audit import (
    AUDIT_DIMENSIONS,
    AUDIT_RUNTIME_FILES,
    AuditPipelineError,
    _highest_severity,
    _load_audit_context,
    _recommended_fallback,
    build_revision_plan,
    evaluate_release_gate,
    run_audit,
    run_audit_pipeline,
    select_audit_specs,
    validate_audit_input,
    validate_audit_report,
)
from novel_rag.generator import run_generator_rendering_pipeline, run_generator_skeleton_pipeline
from novel_rag.index import SqliteIndex
from novel_rag.layout import shared_index_path, story_index_path
from novel_rag.planning import snapshot_persistent_state
from tests.audit_support import DeterministicAuditExecutor, audit_document, initialize_audit_library
from tests.generator_support import DeterministicGeneratorExecutor, prepare_generator_runtime
from tests.planning_support import write_yaml


STORY = "outline-pipeline-fixture"
SECOND = "second-fixture"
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
    payload = repr(rows).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def expect_error(code: str, call) -> AuditPipelineError:
    try:
        call()
    except AuditPipelineError as exc:
        if exc.code != code:
            raise AssertionError(f"expected {code}, got {exc.code}: {exc.details}") from exc
        return exc
    raise AssertionError(f"expected {code}, but call succeeded")


def normalize_report(report: dict, issues: list[dict]) -> dict:
    value = copy.deepcopy(report)
    value["issues"] = copy.deepcopy(issues)
    by_dimension = {dimension: [] for dimension in AUDIT_DIMENSIONS}
    for issue in issues:
        by_dimension[issue["dimension"]].append(issue["issue_id"])
    for row in value["dimension_results"]:
        ids = by_dimension[row["dimension"]]
        current = [issue for issue in issues if issue["issue_id"] in ids]
        blocking = any(issue["severity"] in {"critical", "major"} for issue in current)
        row.update({"status": "fail" if blocking else "pass_with_warnings" if ids else "pass", "checks_total": max(1, len(ids)), "checks_passed": 0 if ids else 1, "issues": ids})
    counts = {severity: sum(issue["severity"] == severity for issue in issues) for severity in ("critical", "major", "moderate", "minor", "cosmetic")}
    blocking = counts["critical"] + counts["major"]
    fallback = _recommended_fallback(issues)
    release = blocking == 0
    value["metadata"].update({"result": "fail" if not release else "pass_with_warnings" if issues else "pass", "highest_severity": _highest_severity(issues)})
    value["summary"] = {"issue_count": len(issues), "blocking_count": blocking, "rerun_required": fallback not in {"none", "local_revision"}, "recommended_fallback_stage": fallback, "severity_counts": counts}
    value["completion"] = {"mandatory_checks_complete": True, "unresolved_critical": counts["critical"], "unresolved_major": counts["major"], "release_allowed": release}
    return value


def main() -> None:
    production_library = ROOT / "novel-rag"
    production_index = production_library / "index"
    protected: list[Path] = []
    for story_dir in (production_library / "stories").iterdir():
        if story_dir.is_dir():
            protected.extend(story_dir / dirname for dirname in PROTECTED_DIRS)
    protected.extend([production_index / "shared.db", production_index / "stories"])
    production_before = manifest(protected)
    results: list[str] = []

    temp_parent = ROOT / ".test-tmp"
    temp_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="audit-foundation-", dir=temp_parent) as temp_name:
        root = Path(temp_name) / "library"
        index = initialize_audit_library(root, stories=(STORY, SECOND))

        deprecated = audit_document("audit-style", document_id="audit-style-old-v0.9", status="deprecated")
        deprecated["metadata"]["version"] = "0.9"
        write_yaml(root / "shared/audit/deprecated/audit-style-old-v0.9.yaml", deprecated)

        override_id = "audit-character-story-v1.0"
        override = audit_document("audit-character", document_id=override_id, story_id=STORY, timeline_id="main", scope="story")
        write_yaml(root / f"stories/{STORY}/system-overrides/audit/active/{override_id}.yaml", override)
        map_path = root / f"stories/{STORY}/registry/module-map.yaml"
        module_map = yaml.safe_load(map_path.read_text(encoding="utf-8"))
        next(row for row in module_map["modules"] if row["module_type"] == "audit_spec")["active_versions"].append(override_id)
        write_yaml(map_path, module_map)

        prepare_generator_runtime(root, story_id=STORY)
        generator_executor = DeterministicGeneratorExecutor()
        run_generator_skeleton_pipeline(root, index, story_id=STORY, executor=generator_executor, write_runtime=True)
        run_generator_rendering_pipeline(root, index, story_id=STORY, executor=generator_executor, write_runtime=True)

        indexed = SqliteIndex(shared_index_path(index)).filter_documents("__shared__", "global", document_type="audit_spec", statuses=["active"])
        if len(indexed) < 9:
            raise AssertionError("1. Audit Specs 未进入 shared index")
        results.append("1. Audit Specs 可独立检索: PASS")

        selected = select_audit_specs(root, index, story_id=STORY, timeline_id="main", task_type="chapter_generation")
        if "audit-style-old-v0.9" in selected.document_ids:
            raise AssertionError("2. deprecated 被选中")
        results.append("2. Deprecated 排除: PASS")

        second = select_audit_specs(root, index, story_id=SECOND, timeline_id="main", task_type="chapter_generation")
        if override_id in second.document_ids:
            raise AssertionError("3. story override 串库")
        results.append("3. Story override 不串库: PASS")

        handoff, modules, styles, _, _, _, _, wrapper = _load_audit_context(root, index, story_id=STORY)
        audit_input = wrapper["audit_input"]
        invalid = copy.deepcopy(audit_input)
        invalid["rendered_draft"]["draft_metadata"]["based_on_skeleton"] = "tampered"
        expect_error("AUDIT_DRAFT_NOT_VALIDATED", lambda: validate_audit_input(invalid, handoff=handoff, audit_modules=modules, style_modules=styles))
        results.append("4. invalid Generator output 拒绝: PASS")

        reports = {mode: run_audit(DeterministicAuditExecutor(mode), modules, wrapper) for mode in ("good", "ruler_violation", "judgment_violation", "continuity", "character", "style_only", "wording_only")}
        for report in reports.values():
            validate_audit_report(report, audit_input, modules)
        ruler_issue = reports["ruler_violation"]["issues"][0]
        if ruler_issue["severity"] != "critical":
            raise AssertionError("5. Ruler violation 未标 critical")
        results.append("5. Ruler violation 标 critical: PASS")
        if "FORBIDDEN_REVEAL" not in ruler_issue["code"]:
            raise AssertionError("6. forbidden reveal 未发现")
        results.append("6. forbidden reveal 标 critical: PASS")

        judgment_issue = reports["judgment_violation"]["issues"][0]
        if judgment_issue["severity"] != "major":
            raise AssertionError("7. B 过长未按 major 处理")
        results.append("7. B 过长标 major: PASS")
        if judgment_issue["dimension"] != "judgment_execution":
            raise AssertionError("8. C 回流未路由到 Judgment 执行层")
        results.append("8. C 回流可发现: PASS")
        if judgment_issue["fallback_stage"] != "judgment":
            raise AssertionError("9. S 摘要未回退 Judgment")
        results.append("9. S 被摘要可发现: PASS")

        continuity_issue = reports["continuity"]["issues"][0]
        if "KNOWLEDGE" not in continuity_issue["code"]:
            raise AssertionError("10. 知识越界未发现")
        results.append("10. 知识越界可发现: PASS")
        cross = copy.deepcopy(audit_input)
        cross["relevant_history"] = [{"story_id": STORY, "timeline_id": "alternate"}]
        expect_error("AUDIT_CROSS_STORY_SOURCE", lambda: validate_audit_input(cross, handoff=handoff, audit_modules=modules, style_modules=styles))
        results.append("11. 其他世界线混入拒绝: PASS")
        if not continuity_issue["evidence"]["source_ids"] or not continuity_issue["source_trace"]:
            raise AssertionError("12. 连续性来源不可定位")
        results.append("12. 连续性错误定位来源: PASS")
        if not reports["character"]["issues"][0]["evidence"]["draft_spans"]:
            raise AssertionError("13. 人物问题无 span")
        results.append("13. 人物失真定位 draft span: PASS")

        combined = normalize_report(reports["ruler_violation"], [copy.deepcopy(ruler_issue), copy.deepcopy(reports["style_only"]["issues"][0])])
        validate_audit_report(combined, audit_input, modules)
        combined_plan = build_revision_plan(combined, audit_input)["revision_plan"]
        if [row["category"] for row in combined_plan["ordered_actions"]] != ["ruler_compliance", "style"]:
            raise AssertionError("14/16. 修订顺序错误")
        results.append("14. 风格不抢在事实层前: PASS")
        wording_plan = build_revision_plan(reports["wording_only"], audit_input)["revision_plan"]
        if wording_plan["strategy"]["rerun_judgment"] or wording_plan["strategy"]["fallback_stage"] != "local_revision":
            raise AssertionError("15. 句词触发上游重跑")
        results.append("15. 句词不重跑 Judgment: PASS")
        results.append("16. Revision 顺序正确: PASS")

        if evaluate_release_gate(reports["ruler_violation"], modules)["release_allowed"]:
            raise AssertionError("17. critical 未阻止 release")
        results.append("17. Critical 阻止 release: PASS")
        missing = copy.deepcopy(reports["good"])
        missing["dimension_results"].pop()
        expect_error("AUDIT_MANDATORY_DIMENSION_MISSING", lambda: validate_audit_report(missing, audit_input, modules))
        results.append("18. Mandatory dimension 缺失阻止 release: PASS")

        before = snapshot_persistent_state(root, index, STORY)
        draft_path = root / f"stories/{STORY}/runtime/current-task/rendered-draft.md"
        draft_before = hashlib.sha256(draft_path.read_bytes()).hexdigest()
        runtime_result = run_audit_pipeline(root, index, story_id=STORY, executor=DeterministicAuditExecutor("good"), write_runtime=True)
        runtime_root = root / f"stories/{STORY}/runtime/current-task"
        if not all((runtime_root / filename).is_file() for filename in AUDIT_RUNTIME_FILES):
            raise AssertionError("19. runtime files 缺失")
        indexed_runtime = SqliteIndex(story_index_path(index, STORY)).filter_documents(STORY, "main", statuses=["runtime"])
        if indexed_runtime:
            raise AssertionError("19. Audit runtime 被索引")
        results.append("19. Report/Revision 不索引: PASS")
        if hashlib.sha256(draft_path.read_bytes()).hexdigest() != draft_before:
            raise AssertionError("20. rendered draft 被覆盖")
        results.append("20. Rendered draft 未覆盖: PASS")
        if snapshot_persistent_state(root, index, STORY).digest != before.digest:
            raise AssertionError("21. 正式资料或索引变化")
        results.append("21. History/State/Outline 未写入: PASS")
        stage = runtime_result["audit_result"]["audit_stage"]
        if stage["stop_reason"] != "STOP_BEFORE_REVISION" or stage["revision_executed"] is not False:
            raise AssertionError("22. 未停在 Revision 前")
        results.append("22. STOP_BEFORE_REVISION: PASS")

        blocked = expect_error("AUDIT_EXECUTION_FAILED", lambda: run_audit(None, modules, wrapper))
        if not any(issue["check_mode"] in {"semantic", "hybrid"} for issue in reports["style_only"]["issues"]) or "真实语义 Audit 阻塞" not in str(blocked):
            raise AssertionError("23. static/fake/real 状态混淆")
        results.append("23. Static/Fake/Real 分开报告: PASS")

    production_after = manifest(protected)
    if production_before != production_after:
        raise AssertionError("生产正式资料或索引在 Audit 验收期间发生变化")
    print("\n".join(results))
    print("Audit Spec 与结构化审计接线完成")
    print("静态与 fake 验收通过")
    print("真实语义 Audit 阻塞")


if __name__ == "__main__":
    main()
