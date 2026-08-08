from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from typing import Mapping

from novel_rag.planning import build_planning_request
from novel_rag.planning import snapshot_persistent_state
from novel_rag.runtime import RuntimeOrchestrator, _artifact_map, runtime_snapshot
from novel_rag.runtime_pipeline import ExistingPipelineRuntimeDriver
from tests.audit_support import DeterministicAuditExecutor, initialize_audit_library
from tests.generator_support import DeterministicGeneratorExecutor
from tests.planning_support import DeterministicPlanningExecutor, import_planning_outlines, rebuild_fixture_indexes


class CombinedPipelineExecutor:
    backend_name = "combined-deterministic-pipeline"
    is_test_backend = True

    def __init__(self):
        self.planning = DeterministicPlanningExecutor()
        self.generator = DeterministicGeneratorExecutor()
        self.audit = DeterministicAuditExecutor()
        self.supports_coverage_repair = self.generator.supports_coverage_repair
        self.records = []
        self.last_response_text = ""

    def run(self, stage: str, system_spec: str, payload: Mapping[str, object], output_schema: Mapping[str, object]):
        if stage in {"ruler", "judgment", "judgment_output_repair"}:
            return self.planning.run(stage, system_spec, payload, output_schema)
        if stage.startswith("generator_"):
            return self.generator.run(stage, system_spec, payload, output_schema)
        if stage == "audit":
            return self.audit.run(stage, system_spec, payload, output_schema)
        raise AssertionError(stage)


def test_existing_pipeline_driver_reuses_formal_validators_end_to_end():
    sandbox = Path.cwd() / ".test-tmp" / f"runtime-pipeline-{uuid.uuid4().hex}"
    library = sandbox / "novel-rag"
    try:
        index = initialize_audit_library(library, stories=("outline-pipeline-fixture",))
        import_planning_outlines(library, index, story_id="outline-pipeline-fixture", chapter=18)
        rebuild_fixture_indexes(library, index)
        executor = CombinedPipelineExecutor()
        driver = ExistingPipelineRuntimeDriver(library, index, executor)
        runtime = RuntimeOrchestrator(library, driver)
        request = build_planning_request(
            story_id="outline-pipeline-fixture",
            timeline_id="main",
            volume=4,
            chapter=18,
            task_type="chapter_generation",
            scene_types=["dialogue", "information", "relationship"],
            target_length=4000,
            output_mode="planning",
            user_request="runtime foundation deterministic E2E",
        )
        request["request_id"] = "runtime-pipeline-001"
        request["task_id"] = "runtime-pipeline-001"
        production_before = snapshot_persistent_state(library, index, "outline-pipeline-fixture")

        result = runtime.start(request, run_id="runtime-pipeline-run-001")
        production_after = snapshot_persistent_state(library, index, "outline-pipeline-fixture")

        task = result["runtime_result"]["task"]
        assert task["lifecycle"]["status"] == "AWAITING_USER_APPROVAL"
        assert not [row for row in task["artifacts"] if row["artifact_type"] == "revision_plan"]
        assert [row for row in task["artifacts"] if row["artifact_type"] == "approval_request"]
        assert executor.planning.calls == ["ruler", "judgment"]
        assert executor.generator.calls == ["generator_skeleton", "generator_rendering"]
        assert executor.audit.calls == ["audit"]
        assert production_after.digest == production_before.digest
        assert next(row for row in task["artifacts"] if row["artifact_type"] == "execution_contract_validation")["validator"] == "validate_execution_contract"
        assert next(row for row in task["artifacts"] if row["artifact_type"] == "audit_report_validation")["validator"] == "validate_audit_report"

        active = task["active_draft"]
        rendered = runtime.store.resolve_active_draft({"runtime_task": task})["content"]
        token = runtime_snapshot({"runtime_task": task})["runtime_snapshot"]["snapshot_token"]
        edited = runtime.submit_author_edit(
            "runtime-pipeline-001",
            command_id="runtime-pipeline-author-edit-001",
            expected_snapshot_token=token,
            base_artifact_id=active["artifact_id"],
            base_draft_sha256=active["sha256"],
            edited_content=str(rendered).rstrip() + "\n\n作者手工调整。\n",
            story_id="outline-pipeline-fixture",
            timeline_id="main",
        )["runtime_result"]["task"]
        assert edited["active_draft"]["producer"] == "author"
        assert edited["lifecycle"]["status"] == "AWAITING_USER_APPROVAL"
        assert executor.audit.calls == ["audit", "audit"]
        audit_input = runtime.store.read_artifact({"runtime_task": edited}, _artifact_map(edited)["audit_input"])
        assert audit_input["provenance"]["active_draft"]["producer"] == "author"
    finally:
        if sandbox.resolve().is_relative_to((Path.cwd() / ".test-tmp").resolve()):
            shutil.rmtree(sandbox, ignore_errors=True)
