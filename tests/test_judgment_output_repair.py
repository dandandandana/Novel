from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from novel_rag.judgment_contract import REQUIRED_ROOT_FIELDS
from novel_rag.planning import PlanningPipelineError, StageModuleSelection, run_judgment_stage


FIXTURE = Path(__file__).parent / "fixtures/judgment-real-02-response.json"


def base_envelope():
    value = json.loads(FIXTURE.read_text(encoding="utf-8"))
    for row in value["generation_plan"]["outline_coverage"]:
        if row["disposition"] == "complete":
            row["disposition"] = "preserved"
    return value


def identities(envelope):
    rows = envelope["generation_plan"]["outline_coverage"]
    ids = [row["outline_node_id"] for row in rows]
    resolved = {"outline_nodes": [{"scope": "chapter", "node_id": value} for value in ids]}
    execution = {"outline_binding": {"coverage": [{"outline_node_id": value, "ruler_disposition": "preserved"} for value in ids]}}
    return execution, resolved


class RepairExecutor:
    backend_name = "repair-test"
    is_test_backend = True
    supports_judgment_repair = True

    def __init__(self, first, second):
        self.responses = [first, second]
        self.calls = []
        self.last_response_text = ""

    def run(self, stage, system_spec, payload, output_schema):
        self.calls.append(stage)
        response = self.responses[len(self.calls) - 1]
        self.last_response_text = response if isinstance(response, str) else json.dumps(response, ensure_ascii=False)
        return copy.deepcopy(response)


MODULES = StageModuleSelection(
    module_type="judgment_spec",
    documents=(),
    system_spec="test judgment spec",
    output_schema={"root": "generation_plan", "required_sections": list(REQUIRED_ROOT_FIELDS)},
)


def execute(first, second):
    executor = RepairExecutor(first, second)
    valid = second if isinstance(second, dict) else base_envelope()
    execution, resolved = identities(valid)
    result = run_judgment_stage(
        executor, MODULES, {"judgment_input": {}},
        execution_contract=execution, resolved_outline_contract=resolved, task_id="repair-test",
    )
    return result, executor


def test_illegal_disposition_triggers_exactly_one_repair():
    invalid = base_envelope()
    invalid["generation_plan"]["outline_coverage"][2]["disposition"] = "complete"
    result, executor = execute(invalid, base_envelope())
    assert result["outline_coverage"]["nodes"][2]["disposition"] == "preserved"
    assert executor.calls == ["judgment", "judgment_output_repair"]


def test_illegal_treatment_triggers_exactly_one_repair():
    invalid = base_envelope()
    invalid["generation_plan"]["scenes"][0]["nodes"][0]["treatment"] = "finished"
    result, executor = execute(invalid, base_envelope())
    assert result["scenes"][0]["nodes"][0]["treatment"] == "merge"
    assert len(executor.calls) == 2


def test_parse_failure_can_enter_repair():
    result, executor = execute("not: [valid", base_envelope())
    assert result["outline_coverage"]["expected_node_count"] == 10
    assert len(executor.calls) == 2


def test_repair_success_passes_formal_validator():
    invalid = base_envelope()
    invalid["generation_plan"]["outline_coverage"][0]["disposition"] = "complete"
    result, _ = execute(invalid, base_envelope())
    assert result["scene_order"] == base_envelope()["generation_plan"]["scene_order"]


def test_repair_still_illegal_stops_without_third_call():
    invalid = base_envelope()
    invalid["generation_plan"]["outline_coverage"][0]["disposition"] = "complete"
    executor = RepairExecutor(invalid, invalid)
    execution, resolved = identities(base_envelope())
    with pytest.raises(PlanningPipelineError) as error:
        run_judgment_stage(executor, MODULES, {"judgment_input": {}}, execution_contract=execution, resolved_outline_contract=resolved)
    assert error.value.code == "JUDGMENT_OUTPUT_REPAIR_FAILED"
    assert executor.calls == ["judgment", "judgment_output_repair"]


def drift_case(mutator):
    invalid = base_envelope()
    invalid["generation_plan"]["outline_coverage"][0]["disposition"] = "complete"
    repaired = base_envelope()
    mutator(repaired["generation_plan"])
    executor = RepairExecutor(invalid, repaired)
    execution, resolved = identities(base_envelope())
    with pytest.raises(PlanningPipelineError) as error:
        run_judgment_stage(executor, MODULES, {"judgment_input": {}}, execution_contract=execution, resolved_outline_contract=resolved)
    assert error.value.code == "JUDGMENT_OUTPUT_REPAIR_FAILED"
    assert any(row["code"] == "JUDGMENT_OUTPUT_SEMANTIC_DRIFT" for row in error.value.details["errors"])
    assert len(executor.calls) == 2


def test_repair_cannot_change_scene_order():
    drift_case(lambda plan: plan["scene_order"].reverse())


def test_repair_cannot_change_node8_priority():
    def mutate(plan):
        plan["scenes"][3]["nodes"][0]["importance"] = "A"
    drift_case(mutate)


def test_repair_cannot_change_node7_information_release():
    def mutate(plan):
        nodes = [node for scene in plan["scenes"] for node in scene["nodes"]]
        nodes[6]["information_release"]["mode"] = "direct_reveal"
    drift_case(mutate)


def test_repair_cannot_delete_node():
    def mutate(plan):
        plan["scenes"][-1]["nodes"].pop()
    drift_case(mutate)


def test_repair_cannot_change_merge_mapping():
    def mutate(plan):
        plan["outline_coverage"][0]["merge_target"] = "different"
    drift_case(mutate)


def test_failed_repair_never_calls_generator():
    invalid = base_envelope()
    invalid["generation_plan"]["outline_coverage"][0]["disposition"] = "complete"
    executor = RepairExecutor(invalid, invalid)
    execution, resolved = identities(base_envelope())
    with pytest.raises(PlanningPipelineError):
        run_judgment_stage(executor, MODULES, {"judgment_input": {}}, execution_contract=execution, resolved_outline_contract=resolved)
    assert "generator_skeleton" not in executor.calls


def test_raw_and_per_attempt_evidence_are_preserved_before_finalization(tmp_path):
    invalid = base_envelope()
    invalid["generation_plan"]["outline_coverage"][0]["disposition"] = "complete"
    executor = RepairExecutor(invalid, base_envelope())
    execution, resolved = identities(base_envelope())
    evidence = tmp_path / "runtime" / "repair-test" / "judgment"
    run_judgment_stage(
        executor, MODULES, {"judgment_input": {}}, execution_contract=execution,
        resolved_outline_contract=resolved, task_id="repair-test", artifacts_root=evidence,
    )
    expected = {
        "raw-response-attempt-01.json", "parsed-response-attempt-01.yaml",
        "canonicalization-report-attempt-01.yaml", "validation-report-attempt-01.yaml",
        "repair-request-attempt-02.yaml", "raw-response-attempt-02.json",
        "parsed-response-attempt-02.yaml", "canonicalization-report-attempt-02.yaml",
        "validation-report-attempt-02.yaml", "judgment-invariant-diff.yaml",
        "repair-summary-attempt-02.yaml",
    }
    assert expected <= {path.name for path in evidence.iterdir()}
    assert json.loads((evidence / "raw-response-attempt-01.json").read_text(encoding="utf-8"))["generation_plan"]
