from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import yaml

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from novel_rag.codex_executor import CodexStageExecutor
from novel_rag.runtime import RuntimeOrchestrator
from novel_rag.runtime_pipeline import ExistingPipelineRuntimeDriver
from scripts.run_codex_self_e2e import compare_manifests, production_manifest
from tests.revision_support import LocalRevisionPlanningDriver
from tests.runtime_support import prepare_library, runtime_request


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the one-call-per-stage real Reviser Foundation acceptance E2E")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--model", default="gpt-5.6-sol")
    parser.add_argument("--reasoning-effort", default="high")
    parser.add_argument("--stage-timeout", type=int, default=900)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    run_root = WORKSPACE_ROOT / "tests" / "runtime" / "reviser-foundation" / args.run_id
    if run_root.exists():
        raise SystemExit(f"isolated run already exists: {run_root}")
    library = prepare_library(run_root)
    before = production_manifest()

    planning_runtime = RuntimeOrchestrator(library, LocalRevisionPlanningDriver())
    stopped = planning_runtime.start(runtime_request(args.task_id))
    if stopped["runtime_result"]["task"]["lifecycle"]["status"] != "STOP_BEFORE_REVISION":
        raise SystemExit("local fixture did not reach STOP_BEFORE_REVISION")

    provider_root = run_root / "provider-calls"
    executor = CodexStageExecutor(
        workspace_root=WORKSPACE_ROOT,
        artifacts_root=provider_root,
        model=args.model,
        reasoning_effort=args.reasoning_effort,
        timeout_seconds=args.stage_timeout,
    )
    runtime = RuntimeOrchestrator(library, ExistingPipelineRuntimeDriver(library, library / "index", executor))
    result = runtime.authorize_revision(
        args.task_id,
        story_id="codex-e2e-fixture",
        authorized_action_ids=["revision-001"],
    )
    calls_after_run = [record.stage for record in executor.records]
    resumed = runtime.resume(args.task_id, story_id="codex-e2e-fixture")
    calls_after_resume = [record.stage for record in executor.records]
    after = production_manifest()
    manifest_diff = compare_manifests(before, after)

    task = result["runtime_result"]["task"]
    resume_result = resumed["runtime_result"]
    acceptance = {
        "result": "PASS" if (
            task["lifecycle"]["status"] == "AWAITING_USER_APPROVAL"
            and calls_after_run == ["reviser", "reaudit"]
            and calls_after_resume == calls_after_run
            and resume_result.get("already_awaiting_user_approval") is True
            and resume_result.get("model_calls") == 0
            and resume_result.get("files_modified") is False
            and manifest_diff["unchanged"] is True
        ) else "FAIL",
        "run_id": args.run_id,
        "task_id": args.task_id,
        "final_state": task["lifecycle"]["status"],
        "model_calls": calls_after_run,
        "model_call_count": len(calls_after_run),
        "resume": {
            "already_awaiting_user_approval": resume_result.get("already_awaiting_user_approval"),
            "model_calls": resume_result.get("model_calls"),
            "artifact_mutations": resume_result.get("files_modified"),
        },
        "production_manifest": manifest_diff,
        "executor": executor.manifest(),
    }
    (run_root / "production-manifest-before.yaml").write_text(
        yaml.safe_dump(before, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    (run_root / "production-manifest-after.yaml").write_text(
        yaml.safe_dump(after, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    (run_root / "production-manifest-diff.yaml").write_text(
        yaml.safe_dump(manifest_diff, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    (run_root / "acceptance.json").write_text(
        json.dumps(acceptance, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(yaml.safe_dump(acceptance, allow_unicode=True, sort_keys=False, width=140).rstrip())
    return 0 if acceptance["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
