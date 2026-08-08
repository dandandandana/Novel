from __future__ import annotations

import argparse
import copy
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from novel_rag.codex_executor import CodexStageExecutor
from novel_rag.layout import runtime_task_root
from novel_rag.runtime_pipeline import ExistingPipelineRuntimeDriver
from novel_rag.runtime_service import RuntimeService
from scripts.run_codex_self_e2e import (
    PRODUCTION_LIBRARY,
    RUNTIME_PARENT,
    STORY_ID,
    compare_manifests,
    production_manifest,
    runtime_not_indexed,
    write_text,
    write_yaml,
)
from scripts.run_runtime_orchestrator_e2e import task_files


def call_metadata(task_root: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in sorted((task_root / "provider-calls").glob("*/call-metadata.json")):
        value = json.loads(path.read_text(encoding="utf-8"))
        value["path"] = str(path)
        rows.append(value)
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Retry one failed stage in the same real Runtime E2E task")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--stage", required=True)
    parser.add_argument("--model", default="gpt-5.6-sol")
    parser.add_argument("--reasoning-effort", default="high")
    parser.add_argument("--stage-timeout", type=int, default=900)
    args = parser.parse_args()

    bundle = (RUNTIME_PARENT / f"e2e-{args.run_id}").resolve()
    bundle.relative_to(WORKSPACE_ROOT.resolve())
    if not bundle.is_dir():
        raise FileNotFoundError(bundle)
    library = bundle / "fixture-library"
    index_root = library / "index"
    task_root = runtime_task_root(library, STORY_ID, args.task_id)
    report_path = bundle / "runtime-e2e-report.yaml"
    report = yaml.safe_load(report_path.read_text(encoding="utf-8"))
    before = production_manifest()
    previous_failure = copy.deepcopy(report.get("failure"))
    calls_before_retry = call_metadata(task_root)
    executors: list[CodexStageExecutor] = []
    retry_report: dict[str, Any] = {
        "stage": args.stage,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "attempts_before": copy.deepcopy(report.get("attempts")),
        "initial_failure": previous_failure,
    }
    try:
        def driver_factory(task_id: str, story_id: str):
            executor = CodexStageExecutor(
                workspace_root=WORKSPACE_ROOT,
                artifacts_root=runtime_task_root(library, story_id, task_id) / "provider-calls",
                model=args.model,
                reasoning_effort=args.reasoning_effort,
                timeout_seconds=args.stage_timeout,
            )
            executors.append(executor)
            return ExistingPipelineRuntimeDriver(library, index_root, executor)

        service = RuntimeService(library, driver_factory)
        result = service.retry(args.task_id, stage=args.stage, story_id=STORY_ID)
        task = result["runtime_result"]["task"]
        inspection = service.inspect(args.task_id, story_id=STORY_ID)["runtime_inspection"]
        before_resume = task_files(task_root)
        calls_before_resume = len(call_metadata(task_root))
        factories_before_resume = len(executors)
        terminal_resume = service.resume(args.task_id, story_id=STORY_ID)
        after_resume = task_files(task_root)
        calls_after_resume = len(call_metadata(task_root))
        artifact_types = {row["artifact_type"]: row for row in task["artifacts"]}
        checks = {
            "same_task_id": task["task_id"] == args.task_id,
            "terminal_state": task["lifecycle"]["status"] == "STOP_BEFORE_REVISION",
            "audit_report_validator_legal": artifact_types.get("audit_report_validation", {}).get("validator_result", {}).get("status") == "passed",
            "revision_plan_validator_legal": artifact_types.get("revision_plan_validation", {}).get("validator_result", {}).get("status") == "passed",
            "revision_not_executed": task["stop"]["reason"] == "STOP_BEFORE_REVISION",
            "production_write_forbidden": inspection["production_write_allowed"] is False,
            "runtime_index_forbidden": inspection["runtime_index_allowed"] is False,
            "terminal_resume_noop": terminal_resume["runtime_result"].get("already_at_terminal_boundary") is True,
            "terminal_resume_zero_model_calls": calls_after_resume == calls_before_resume,
            "terminal_resume_no_factory": len(executors) == factories_before_resume,
            "terminal_resume_zero_file_changes": after_resume == before_resume,
            "failed_attempt_preserved": (task_root / "attempts" / args.stage / "attempt-01" / "attempt.yaml").is_file(),
            "retry_attempt_separate": (task_root / "attempts" / args.stage / "attempt-02" / "attempt.yaml").is_file(),
        }
        if not all(checks.values()):
            raise AssertionError(f"same-task retry completion checks failed: {checks}")
        index_evidence = runtime_not_indexed(index_root)
        all_calls = call_metadata(task_root)
        retry_report.update({
            "status": "passed",
            "finished_at": datetime.now(timezone.utc).isoformat(),
            "calls_before_retry": len(calls_before_retry),
            "calls_after_retry": len(all_calls),
            "new_model_calls": len(all_calls) - len(calls_before_retry),
            "attempts_after": copy.deepcopy(task["attempts"]),
        })
        report.update({
            "status": "PASS",
            "failure": None,
            "initial_failure": previous_failure,
            "retry": retry_report,
            "terminal_state": task["lifecycle"]["status"],
            "current_stage": task["lifecycle"]["current_stage"],
            "attempts": copy.deepcopy(task["attempts"]),
            "artifact_count": len(task["artifacts"]),
            "checkpoint_count": len(task["checkpoints"]),
            "model_calls": len(all_calls),
            "model_stages": [row.get("stage") for row in all_calls],
            "terminal_resume_model_calls": calls_after_resume - calls_before_resume,
            "terminal_resume": terminal_resume,
            "checks": checks,
            "runtime_not_indexed": index_evidence,
            "runtime_path": str(task_root),
        })
    except Exception as exc:
        retry_report.update({"status": "failed", "finished_at": datetime.now(timezone.utc).isoformat(), "failure": {"type": type(exc).__name__, "message": str(exc)}})
        report["retry"] = retry_report
        report["status"] = "FAIL"
        report["failure"] = retry_report["failure"]
        raise
    finally:
        after = production_manifest()
        difference = compare_manifests(before, after)
        report["production_manifest"] = difference
        if not difference["unchanged"]:
            report["status"] = "FAIL"
        report["finished_at"] = datetime.now(timezone.utc).isoformat()
        report.setdefault("executor_manifests", []).extend(executor.manifest() for executor in executors)
        write_yaml(report_path, report)
        write_yaml(bundle / "production-manifest-after-retry.yaml", after)
        write_yaml(bundle / "production-manifest-diff-retry.yaml", difference)
        write_text(bundle / "completion-report.md", f"""# Runtime Orchestrator Real E2E

- status: {report['status']}
- task_id: {args.task_id}
- run_id: {args.run_id}
- retry_stage: {args.stage}
- retry_new_model_calls: {retry_report.get('new_model_calls')}
- terminal_state: {report.get('terminal_state')}
- model_calls_total: {report.get('model_calls')}
- terminal_resume_model_calls: {report.get('terminal_resume_model_calls')}
- production_manifest_unchanged: {difference['unchanged']}
- initial_failure: {previous_failure}
- unresolved: {report.get('failure') or 'none'}
""")
        print(yaml.safe_dump({
            "status": report["status"],
            "task_id": args.task_id,
            "run_id": args.run_id,
            "retry_stage": args.stage,
            "terminal_state": report.get("terminal_state"),
            "model_calls": report.get("model_calls"),
            "terminal_resume_model_calls": report.get("terminal_resume_model_calls"),
            "production_unchanged": difference["unchanged"],
            "failure": report.get("failure"),
        }, allow_unicode=True, sort_keys=False, width=140).rstrip())
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
