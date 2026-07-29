from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from novel_rag.runtime import ArtifactPayload, RuntimeOrchestratorError, StageOutcome


STAGE_ARTIFACTS: dict[str, dict[str, Any]] = {
    "ruler": {
        "planning_request": {"request": "ok"},
        "outline_stack": {"stack": "ok"},
        "resolved_outline_contract": {"contract": "ok"},
        "retrieved_context": {"context": "ok"},
        "ruler_input": {"input": "ok"},
        "execution_contract": {"execution_contract": "ok"},
        "execution_contract_validation": {"status": "passed"},
        "writing_context": {"writing_context": "ok"},
        "judgment_input": {"judgment_input": "ok"},
    },
    "judgment": {
        "generation_plan": {"generation_plan": "ok"},
        "generation_plan_validation": {"status": "passed"},
        "planning_validation": {"status": "passed"},
        "generator_input": {"generator_input": "ok"},
    },
    "generator_skeleton": {
        "generator_input": {"generator_input": "ok"},
        "skeleton_draft": ArtifactPayload("# skeleton\n", ".md"),
        "skeleton_output": {"content": "# skeleton\n"},
        "draft_coverage_skeleton": {"coverage": "ok"},
        "skeleton_validation": {"status": "passed"},
    },
    "generator_rendering": {
        "rendered_draft": ArtifactPayload("# rendered\n", ".md"),
        "rendering_output": {"content": "# rendered\n"},
        "draft_coverage_rendering": {"coverage": "ok"},
        "rendering_validation": {"status": "passed"},
        "audit_input": {"audit_input": "ok"},
    },
    "audit": {
        "audit_input": {"audit_input": "ok"},
        "audit_report": {"audit_report": "ok"},
        "audit_report_validation": {"status": "passed"},
    },
    "revision_plan": {
        "revision_plan": {"revision_plan": "ok"},
        "revision_plan_validation": {"status": "passed"},
    },
}


class DeterministicRuntimeDriver:
    backend_name = "deterministic-runtime-test"
    is_test_backend = True

    def __init__(self, *, fail_stage: str | None = None, fail_times: int = 1) -> None:
        self.fail_stage = fail_stage
        self.fail_times = fail_times
        self.calls: list[str] = []

    def execute(
        self,
        stage_id: str,
        task: Mapping[str, Any],
        artifacts: Mapping[str, Mapping[str, Any]],
        attempt_root: Path,
    ) -> StageOutcome:
        self.calls.append(stage_id)
        if stage_id == self.fail_stage and self.calls.count(stage_id) <= self.fail_times:
            raise RuntimeError(f"deterministic failure at {stage_id}")
        return StageOutcome(
            artifacts=STAGE_ARTIFACTS[stage_id],
            validation={"status": "passed", "validator": stage_id},
            raw_response={"stage": stage_id, "raw": True},
            parsed_response={"stage": stage_id, "parsed": True},
            canonicalized_response={"stage": stage_id, "canonical": True},
            executor={"backend": self.backend_name, "deterministic_test_backend": True},
        )


def runtime_request(task_id: str = "runtime-task-001", *, story_id: str = "codex-e2e-fixture", timeline_id: str = "main") -> dict[str, Any]:
    return {
        "request_id": task_id,
        "task_id": task_id,
        "story_id": story_id,
        "timeline_id": timeline_id,
        "volume": 1,
        "chapter": 1,
        "scene": None,
        "task_type": "chapter_generation",
    }


def prepare_library(root: Path, story_id: str = "codex-e2e-fixture") -> Path:
    library = root / "novel-rag"
    (library / "stories" / story_id / "runtime").mkdir(parents=True)
    return library
