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
    CHAPTER,
    RUNTIME_PARENT,
    STORY_ID,
    TIMELINE_ID,
    VOLUME,
    CliRecorder,
    compare_manifests,
    initialize_fixture,
    planning_request,
    production_manifest,
    runtime_not_indexed,
    sha256_file,
    write_text,
    write_yaml,
)


def task_files(root: Path) -> dict[str, dict[str, Any]]:
    return {
        path.relative_to(root).as_posix(): {
            "bytes": path.stat().st_size,
            "mtime_ns": path.stat().st_mtime_ns,
            "sha256": sha256_file(path),
        }
        for path in sorted(root.rglob("*")) if path.is_file()
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run exactly one real Runtime Orchestrator E2E")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--model", default="gpt-5.6-sol")
    parser.add_argument("--reasoning-effort", default="high")
    parser.add_argument("--stage-timeout", type=int, default=900)
    args = parser.parse_args()

    bundle = (RUNTIME_PARENT / f"e2e-{args.run_id}").resolve()
    bundle.relative_to(WORKSPACE_ROOT.resolve())
    if bundle.exists():
        raise FileExistsError(f"runtime E2E bundle already exists: {bundle}")
    for name in ("outline", "logs", "runtime"):
        (bundle / name).mkdir(parents=True, exist_ok=True)
    library = bundle / "fixture-library"
    index_root = library / "index"
    recorder = CliRecorder(library, index_root, bundle / "logs" / "cli")
    before = production_manifest()
    write_yaml(bundle / "production-manifest-before.yaml", before)
    report: dict[str, Any] = {
        "status": "FAIL",
        "run_id": args.run_id,
        "task_id": args.task_id,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "identity": {"story_id": STORY_ID, "timeline_id": TIMELINE_ID, "volume": VOLUME, "chapter": CHAPTER},
        "model": args.model,
        "reasoning_effort": args.reasoning_effort,
    }
    executors: list[CodexStageExecutor] = []
    try:
        initialize_fixture(bundle, recorder)
        status = CodexStageExecutor.status()
        write_yaml(bundle / "executor-status.yaml", {"executor_status": status})
        if not status.get("available") or not status.get("authenticated") or not all(status.get("stages", {}).values()):
            raise RuntimeError("real Codex executor unavailable or unauthenticated")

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
        request = planning_request()
        request["request_id"] = args.task_id
        request["task_id"] = args.task_id
        result = service.start(
            request,
            run_id=args.run_id,
            executor={"provider": "codex", "model": args.model, "reasoning_effort": args.reasoning_effort},
        )
        task = result["runtime_result"]["task"]
        inspection = service.inspect(args.task_id, story_id=STORY_ID)["runtime_inspection"]
        task_root = runtime_task_root(library, STORY_ID, args.task_id)
        before_resume = task_files(task_root)
        calls_before_resume = sum(len(executor.records) for executor in executors)
        factories_before_resume = len(executors)
        terminal_resume = service.resume(args.task_id, story_id=STORY_ID)
        after_resume = task_files(task_root)
        calls_after_resume = sum(len(executor.records) for executor in executors)

        artifact_types = {row["artifact_type"]: row for row in task["artifacts"]}
        checks = {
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
        }
        if not all(checks.values()):
            raise AssertionError(f"Runtime E2E completion checks failed: {checks}")
        index_evidence = runtime_not_indexed(index_root)
        report.update({
            "status": "PASS",
            "terminal_state": task["lifecycle"]["status"],
            "current_stage": task["lifecycle"]["current_stage"],
            "attempts": copy.deepcopy(task["attempts"]),
            "artifact_count": len(task["artifacts"]),
            "checkpoint_count": len(task["checkpoints"]),
            "model_calls": calls_before_resume,
            "model_stages": [record.stage for executor in executors for record in executor.records],
            "terminal_resume_model_calls": calls_after_resume - calls_before_resume,
            "terminal_resume": terminal_resume,
            "checks": checks,
            "runtime_not_indexed": index_evidence,
            "runtime_path": str(task_root),
        })
    except Exception as exc:
        report["failure"] = {"type": type(exc).__name__, "message": str(exc)}
        raise
    finally:
        after = production_manifest()
        difference = compare_manifests(before, after)
        write_yaml(bundle / "production-manifest-after.yaml", after)
        write_yaml(bundle / "production-manifest-diff.yaml", difference)
        report["production_manifest"] = difference
        if not difference["unchanged"]:
            report["status"] = "FAIL"
        report["finished_at"] = datetime.now(timezone.utc).isoformat()
        report["executor_manifests"] = [executor.manifest() for executor in executors]
        write_yaml(bundle / "runtime-e2e-report.yaml", report)
        write_text(bundle / "completion-report.md", f"""# Runtime Orchestrator Real E2E

- status: {report['status']}
- task_id: {args.task_id}
- run_id: {args.run_id}
- terminal_state: {report.get('terminal_state')}
- model_calls: {report.get('model_calls')}
- terminal_resume_model_calls: {report.get('terminal_resume_model_calls')}
- production_manifest_unchanged: {difference['unchanged']}
- unresolved: {report.get('failure') or 'none'}
""")
        print(yaml.safe_dump({
            "status": report["status"],
            "task_id": args.task_id,
            "run_id": args.run_id,
            "bundle": str(bundle),
            "terminal_state": report.get("terminal_state"),
            "model_calls": report.get("model_calls"),
            "terminal_resume_model_calls": report.get("terminal_resume_model_calls"),
            "production_unchanged": difference["unchanged"],
            "failure": report.get("failure"),
        }, allow_unicode=True, sort_keys=False, width=140).rstrip())
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
