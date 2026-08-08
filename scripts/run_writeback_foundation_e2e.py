from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Mapping

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from novel_rag.codex_executor import CodexStageExecutor
from novel_rag.writeback import canonicalize_prose, production_manifest, validate_state_delta_proposal
from novel_rag.writeback_runtime import CanonicalWritebackManager
from tests.writeback_support import (
    STORY_ID,
    TASK_ID,
    approved_draft_hash,
    awaiting_approval_task,
    latest_artifact,
)


def _artifact_value(manager: CanonicalWritebackManager, task: Mapping[str, Any], artifact_type: str) -> Any:
    return manager._read_artifact(task, latest_artifact(task, artifact_type))


def _history_candidate(draft: str, draft_sha256: str) -> dict[str, Any]:
    canonical = canonicalize_prose(draft)
    start = canonical.index("你好")
    end = start + len("你好")
    evidence_hash = hashlib.sha256(canonical[start:end].encode("utf-8")).hexdigest()
    return {
        "schema_version": "state-delta-proposal-v1.0",
        "task_id": TASK_ID,
        "story_id": STORY_ID,
        "timeline_id": "main",
        "source_draft_sha256": draft_sha256,
        "extraction": {"executor": "codex-cli-real", "model_calls": 1},
        "history_events": [{
            "delta_id": "history-explicit-greeting",
            "type": "history_event",
            "target": "history/events/explicit-greeting.yaml",
            "before": None,
            "after": {
                "metadata": {
                    "document_id": "history-event-explicit-greeting",
                    "story_id": STORY_ID,
                    "timeline_id": "main",
                    "document_type": "history",
                    "title": "Explicit greeting event",
                    "volume": 1,
                    "chapter": 1,
                    "scene": None,
                    "event_id": "explicit-greeting",
                    "source_draft_sha256": draft_sha256,
                    "source_span": {"start": start, "end": end},
                    "version": "1.0",
                    "status": "canon",
                },
                "event_summary": "A character explicitly says hello and the other character nods.",
                "content": canonical,
            },
            "evidence_span": {"start": start, "end": end},
            "evidence_text_hash": evidence_hash,
            "confidence": 1.0,
            "operation": "add",
            "expected_before_hash": None,
            "required": True,
            "requires_review": False,
        }],
        "character_state_changes": [],
        "world_state_changes": [],
        "outline_progress": [],
    }


def run(output_root: Path, *, model: str, reasoning_effort: str, timeout_seconds: int) -> dict[str, Any]:
    output_root = output_root.resolve()
    if output_root.exists():
        raise FileExistsError(f"isolated E2E target already exists: {output_root}")
    output_root.mkdir(parents=True)
    library, index, runtime, _ = awaiting_approval_task(output_root)
    manager = CanonicalWritebackManager(library, index)
    draft_sha256 = approved_draft_hash(runtime)
    approval_result = manager.approve(TASK_ID, story_id=STORY_ID, draft_sha256=draft_sha256)
    task = runtime.store.load(TASK_ID, story_id=STORY_ID)["runtime_task"]
    revised_record = latest_artifact(task, "revised_draft")
    revised_path = runtime.store.task_root(STORY_ID, TASK_ID) / str(revised_record["path"])
    revised_draft = revised_path.read_text(encoding="utf-8")
    candidate = _history_candidate(revised_draft, draft_sha256)
    provider_root = runtime.store.task_root(STORY_ID, TASK_ID) / "state-delta-provider-call"
    executor = CodexStageExecutor(
        workspace_root=Path(__file__).resolve().parents[1],
        artifacts_root=provider_root,
        model=model,
        reasoning_effort=reasoning_effort,
        timeout_seconds=timeout_seconds,
    )
    response = executor.run(
        "state_delta_extraction",
        """
This is the only real State Delta Extraction call for an isolated production-like acceptance fixture.
The approved prose explicitly contains a spoken greeting and a nod. Review the supplied candidate proposal.
Return it unchanged when those facts are explicitly supported. Do not add character/world/outline changes and do
not change any identity, path, hash, evidence span, before image, after image, or transaction field.
""".strip(),
        {
            "task_id": TASK_ID,
            "approved_draft_sha256": draft_sha256,
            "approved_final_prose": canonicalize_prose(revised_draft),
            "current_production_context": {"history_target_exists": False},
            "candidate_proposal": candidate,
        },
        {
            "root": "state_delta_proposal",
            "required_sections": [
                "schema_version", "task_id", "story_id", "timeline_id", "source_draft_sha256",
                "extraction", "history_events", "character_state_changes", "world_state_changes", "outline_progress",
            ],
        },
    )
    if not isinstance(response, Mapping) or not isinstance(response.get("state_delta_proposal"), Mapping):
        raise RuntimeError("real State Delta Extraction returned an invalid envelope")
    proposal = dict(response["state_delta_proposal"])
    delta_validation = validate_state_delta_proposal(
        proposal,
        approved_draft=revised_draft,
        approved_draft_sha256=draft_sha256,
        library_root=library,
        story_id=STORY_ID,
        timeline_id="main",
    )
    if delta_validation["status"] != "passed":
        raise RuntimeError("real State Delta Extraction failed formal validation: " + json.dumps(delta_validation, ensure_ascii=False))
    before = production_manifest(library, index, STORY_ID)
    dry_run = manager.dry_run(TASK_ID, story_id=STORY_ID, state_delta_proposal=proposal)
    after_dry_run = production_manifest(library, index, STORY_ID)
    if before != after_dry_run:
        raise RuntimeError("dry-run mutated production")
    commit = manager.writeback(TASK_ID, story_id=STORY_ID)
    resumed = runtime.resume(TASK_ID, story_id=STORY_ID)
    duplicate = manager.writeback(TASK_ID, story_id=STORY_ID)
    task = runtime.store.load(TASK_ID, story_id=STORY_ID)["runtime_task"]
    approval = _artifact_value(manager, task, "approval")
    plan = _artifact_value(manager, task, "writeback_plan")
    preview = _artifact_value(manager, task, "writeback_preview")
    journal = _artifact_value(manager, task, "transaction_journal")
    verification = _artifact_value(manager, task, "writeback_verification")
    report = {
        "result": "PASS",
        "fixture": {"root": str(output_root), "story_id": STORY_ID, "task_id": TASK_ID, "real_story_data_used": False},
        "approval": {
            "status": approval_result["runtime_result"]["status"],
            "approval_id": approval["approval_id"],
            "approved_draft_sha256": approval["approved_draft_sha256"],
            "reaudit_sha256": approval["approved_reaudit_report_sha256"],
        },
        "state_delta": {
            "executor": executor.backend_name,
            "model": model,
            "reasoning_effort": reasoning_effort,
            "real_model_calls": len(executor.records),
            "validation": delta_validation,
        },
        "dry_run": preview,
        "transaction": {
            "transaction_id": plan["transaction_id"],
            "before_manifest": plan["production_before"]["manifest_sha256"],
            "operations": [row["type"] for row in plan["operations"]],
            "journal_status": journal["status"],
            "commit_result": commit["runtime_result"]["commit_result"],
        },
        "verification": verification,
        "idempotency": {
            "resume": resumed["runtime_result"],
            "second_writeback": duplicate["runtime_result"],
        },
    }
    (output_root / "canonical-writeback-e2e-report.yaml").write_text(
        yaml.safe_dump(report, allow_unicode=True, sort_keys=False, width=120),
        encoding="utf-8",
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--model", default="gpt-5.6-sol")
    parser.add_argument("--reasoning-effort", default="high")
    parser.add_argument("--timeout-seconds", type=int, default=900)
    args = parser.parse_args()
    result = run(args.output_root, model=args.model, reasoning_effort=args.reasoning_effort, timeout_seconds=args.timeout_seconds)
    print(yaml.safe_dump(result, allow_unicode=True, sort_keys=False, width=120).rstrip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
