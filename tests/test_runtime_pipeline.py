from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from typing import Mapping

from novel_rag.planning import build_planning_request
from novel_rag.planning import snapshot_persistent_state
from novel_rag.runtime import RuntimeOrchestrator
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
        assert task["lifecycle"]["status"] == "STOP_BEFORE_REVISION"
        assert executor.planning.calls == ["ruler", "judgment"]
        assert executor.generator.calls == ["generator_skeleton", "generator_rendering"]
        assert executor.audit.calls == ["audit"]
        assert production_after.digest == production_before.digest
        assert next(row for row in task["artifacts"] if row["artifact_type"] == "execution_contract_validation")["validator"] == "validate_execution_contract"
        assert next(row for row in task["artifacts"] if row["artifact_type"] == "audit_report_validation")["validator"] == "validate_audit_report"
    finally:
        if sandbox.resolve().is_relative_to((Path.cwd() / ".test-tmp").resolve()):
            shutil.rmtree(sandbox, ignore_errors=True)
