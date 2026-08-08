from __future__ import annotations

import copy
import hashlib

import yaml

import pytest

from novel_rag.revision import (
    RevisionPipelineError,
    build_reaudit_input,
    build_revision_authorization,
    prepare_revision_execution,
    run_reaudit,
    run_revision_execution,
    sha256_text,
    stable_hash,
    validate_reaudit_report,
    validate_revision_authorization,
    validate_revision_execution,
)
from novel_rag.runtime import RuntimeOrchestrator, RuntimeOrchestratorError
from novel_rag.runtime_pipeline import ExistingPipelineRuntimeDriver
from tests.revision_support import (
    LOCAL_DRAFT,
    DeterministicRevisionExecutor,
    LocalRevisionPlanningDriver,
    local_audit_report,
    local_revision_plan,
)
from tests.runtime_support import prepare_library, runtime_request


TASK_ID = "revision-fixture-001"
STORY_ID = "codex-e2e-fixture"


def _stopped_task(tmp_path, *, fallback_stage="local_revision", target=True):
    library = prepare_library(tmp_path)
    initial = RuntimeOrchestrator(library, LocalRevisionPlanningDriver(fallback_stage=fallback_stage, target=target))
    result = initial.start(runtime_request(TASK_ID))
    assert result["runtime_result"]["task"]["lifecycle"]["status"] == "STOP_BEFORE_REVISION"
    return library


def _revision_runtime(library, executor=None):
    executor = executor or DeterministicRevisionExecutor()
    driver = ExistingPipelineRuntimeDriver(library, library / "index", executor)
    return RuntimeOrchestrator(library, driver), executor


def _module_fixture():
    report = local_audit_report()
    plan = local_revision_plan()
    plan_hash = stable_hash(plan)
    identity = {"story_id": STORY_ID, "timeline_id": "main", "task_id": TASK_ID}
    authorization = build_revision_authorization(
        task_id=TASK_ID,
        identity=identity,
        revision_plan=plan,
        revision_plan_sha256=plan_hash,
        source_rendered_draft_sha256=sha256_text(LOCAL_DRAFT),
        authorized_action_ids=["revision-001"],
        authorized_at="2026-07-29T00:00:00+00:00",
    )
    execution_contract = {"must_preserve": ["facts", "intent", "scene order"]}
    generation_plan = {"chapter_core": "greeting", "outline_coverage": {"nodes": []}, "scenes": []}
    writing_context = {"characters": ["她", "他"]}
    contract = prepare_revision_execution(
        task_id=TASK_ID,
        identity=identity,
        rendered_draft=LOCAL_DRAFT,
        rendered_draft_sha256=sha256_text(LOCAL_DRAFT),
        audit_report=report,
        revision_plan=plan,
        revision_plan_sha256=plan_hash,
        authorization=authorization,
        execution_contract=execution_contract,
        generation_plan=generation_plan,
        writing_context=writing_context,
    )
    return {
        "report": report,
        "plan": plan,
        "plan_hash": plan_hash,
        "identity": identity,
        "authorization": authorization,
        "execution_contract": execution_contract,
        "generation_plan": generation_plan,
        "writing_context": writing_context,
        "contract": contract,
    }


def test_local_revision_runtime_reaches_awaiting_user_approval(tmp_path):
    library = _stopped_task(tmp_path)
    runtime, executor = _revision_runtime(library)

    result = runtime.authorize_revision(TASK_ID, story_id=STORY_ID, authorized_action_ids=["revision-001"])
    task = result["runtime_result"]["task"]

    assert task["lifecycle"]["status"] == "AWAITING_USER_APPROVAL"
    assert executor.calls == ["reviser", "reaudit"]
    assert task["attempts"]["revision_authorization"] == 1
    assert task["attempts"]["revision_preparation"] == 1
    assert task["attempts"]["revision_execution"] == 1
    assert task["attempts"]["reaudit"] == 1
    assert task["attempts"]["approval_gate"] == 1
    assert task["active_draft"]["artifact_type"] == "revised_draft"
    assert task["active_draft"]["producer"] == "reviser"
    latest = {row["artifact_type"]: row for row in task["artifacts"] if row["status"] == "validated"}
    for name in (
        "revision_authorization", "revision_execution_contract", "revised_draft", "revision_execution_report",
        "revision_diff", "revision_validation", "reaudit_report", "reaudit_validation", "approval_request",
    ):
        assert name in latest


def test_stop_before_revision_resume_does_not_enter_reviser(tmp_path):
    library = _stopped_task(tmp_path)
    runtime, executor = _revision_runtime(library)

    result = runtime.resume(TASK_ID, story_id=STORY_ID)

    assert result["runtime_result"]["already_at_terminal_boundary"] is True
    assert executor.calls == []


def test_upstream_fallback_refuses_authorization_without_model_call(tmp_path):
    library = _stopped_task(tmp_path, fallback_stage="ruler")
    runtime, executor = _revision_runtime(library)

    with pytest.raises(RuntimeOrchestratorError) as caught:
        runtime.authorize_revision(TASK_ID, story_id=STORY_ID, authorized_action_ids=["revision-001"])

    assert caught.value.code == "REVISION_UPSTREAM_FALLBACK_REQUIRED"
    assert executor.calls == []


def test_awaiting_user_approval_resume_is_zero_call_noop(tmp_path):
    library = _stopped_task(tmp_path)
    runtime, executor = _revision_runtime(library)
    runtime.authorize_revision(TASK_ID, story_id=STORY_ID, authorized_action_ids=["revision-001"])
    calls_before = list(executor.calls)

    result = runtime.resume(TASK_ID, story_id=STORY_ID)

    assert result["runtime_result"]["already_awaiting_user_approval"] is True
    assert result["runtime_result"]["model_calls"] == 0
    assert result["runtime_result"]["files_modified"] is False
    assert executor.calls == calls_before


def test_authorization_is_bound_to_draft_plan_and_identity():
    fixture = _module_fixture()

    validation = validate_revision_authorization(
        fixture["authorization"],
        task_id=TASK_ID,
        identity=fixture["identity"],
        revision_plan=fixture["plan"],
        revision_plan_sha256=fixture["plan_hash"],
        source_rendered_draft_sha256=sha256_text(LOCAL_DRAFT),
    )

    assert validation["status"] == "passed"
    assert validation["authorized_action_ids"] == ["revision-001"]


def test_stale_authorization_is_rejected():
    fixture = _module_fixture()
    stale = copy.deepcopy(fixture["authorization"])
    stale["revision_plan_sha256"] = "0" * 64

    with pytest.raises(RevisionPipelineError) as caught:
        validate_revision_authorization(
            stale,
            task_id=TASK_ID,
            identity=fixture["identity"],
            revision_plan=fixture["plan"],
            revision_plan_sha256=fixture["plan_hash"],
            source_rendered_draft_sha256=sha256_text(LOCAL_DRAFT),
        )

    assert caught.value.code == "REVISION_AUTHORIZATION_STALE"


def test_authorization_cannot_select_unknown_action():
    fixture = _module_fixture()

    with pytest.raises(RevisionPipelineError) as caught:
        build_revision_authorization(
            task_id=TASK_ID,
            identity=fixture["identity"],
            revision_plan=fixture["plan"],
            revision_plan_sha256=fixture["plan_hash"],
            source_rendered_draft_sha256=sha256_text(LOCAL_DRAFT),
            authorized_action_ids=["revision-999"],
        )

    assert caught.value.code == "REVISION_UNAUTHORIZED_ACTION"


def test_unresolved_target_span_is_rejected():
    fixture = _module_fixture()
    plan = copy.deepcopy(fixture["plan"])
    report = copy.deepcopy(fixture["report"])
    plan["ordered_actions"][0]["target"] = {}
    report["issues"][0]["affected_scope"] = {}
    report["issues"][0]["evidence"] = {"draft_spans": []}
    plan_hash = stable_hash(plan)
    authorization = build_revision_authorization(
        task_id=TASK_ID,
        identity=fixture["identity"],
        revision_plan=plan,
        revision_plan_sha256=plan_hash,
        source_rendered_draft_sha256=sha256_text(LOCAL_DRAFT),
        authorized_action_ids=["revision-001"],
    )

    with pytest.raises(RevisionPipelineError) as caught:
        prepare_revision_execution(
            task_id=TASK_ID,
            identity=fixture["identity"],
            rendered_draft=LOCAL_DRAFT,
            rendered_draft_sha256=sha256_text(LOCAL_DRAFT),
            audit_report=report,
            revision_plan=plan,
            revision_plan_sha256=plan_hash,
            authorization=authorization,
            execution_contract=fixture["execution_contract"],
            generation_plan=fixture["generation_plan"],
            writing_context=fixture["writing_context"],
        )

    assert caught.value.code == "REVISION_TARGET_UNRESOLVED"


def test_overlapping_incompatible_actions_are_rejected():
    fixture = _module_fixture()
    plan = copy.deepcopy(fixture["plan"])
    report = copy.deepcopy(fixture["report"])
    second_issue = copy.deepcopy(report["issues"][0])
    second_issue["issue_id"] = "voice-local"
    second_issue["dimension"] = "character"
    report["issues"].append(second_issue)
    second_action = copy.deepcopy(plan["ordered_actions"][0])
    second_action.update({"action_id": "revision-002", "order": 2, "issue_ids": ["voice-local"], "category": "character", "operation": "rewrite voice"})
    plan["ordered_actions"].append(second_action)
    plan_hash = stable_hash(plan)
    authorization = build_revision_authorization(
        task_id=TASK_ID,
        identity=fixture["identity"],
        revision_plan=plan,
        revision_plan_sha256=plan_hash,
        source_rendered_draft_sha256=sha256_text(LOCAL_DRAFT),
        authorized_action_ids=["revision-001", "revision-002"],
    )

    with pytest.raises(RevisionPipelineError) as caught:
        prepare_revision_execution(
            task_id=TASK_ID,
            identity=fixture["identity"],
            rendered_draft=LOCAL_DRAFT,
            rendered_draft_sha256=sha256_text(LOCAL_DRAFT),
            audit_report=report,
            revision_plan=plan,
            revision_plan_sha256=plan_hash,
            authorization=authorization,
            execution_contract=fixture["execution_contract"],
            generation_plan=fixture["generation_plan"],
            writing_context=fixture["writing_context"],
        )

    assert caught.value.code == "REVISION_ACTION_CONFLICT"


def test_revision_validator_rejects_unauthorized_region_change():
    fixture = _module_fixture()
    result = run_revision_execution(
        DeterministicRevisionExecutor(),
        contract=fixture["contract"],
        rendered_draft=LOCAL_DRAFT,
        authorization=fixture["authorization"],
        revision_plan=fixture["plan"],
        audit_report=fixture["report"],
        execution_contract=fixture["execution_contract"],
        generation_plan=fixture["generation_plan"],
    )

    with pytest.raises(RevisionPipelineError) as caught:
        validate_revision_execution(
            revised_draft=result["revised_draft"] + "越权",
            rendered_draft=LOCAL_DRAFT,
            authorization=fixture["authorization"],
            revision_plan=fixture["plan"],
            audit_report=fixture["report"],
            execution_contract=fixture["execution_contract"],
            generation_plan=fixture["generation_plan"],
            revision_execution_contract=fixture["contract"],
            revision_execution_report=result["revision_execution_report"],
            revision_diff=result["revision_diff"],
        )

    assert caught.value.code == "REVISION_UNAUTHORIZED_CHANGE"


def test_revision_validator_rejects_incomplete_diff():
    fixture = _module_fixture()
    result = run_revision_execution(
        DeterministicRevisionExecutor(), contract=fixture["contract"], rendered_draft=LOCAL_DRAFT,
        authorization=fixture["authorization"], revision_plan=fixture["plan"], audit_report=fixture["report"],
        execution_contract=fixture["execution_contract"], generation_plan=fixture["generation_plan"],
    )
    broken = copy.deepcopy(result["revision_diff"])
    broken["entries"][0].pop("before_hash")

    with pytest.raises(RevisionPipelineError) as caught:
        validate_revision_execution(
            revised_draft=result["revised_draft"], rendered_draft=LOCAL_DRAFT,
            authorization=fixture["authorization"], revision_plan=fixture["plan"], audit_report=fixture["report"],
            execution_contract=fixture["execution_contract"], generation_plan=fixture["generation_plan"],
            revision_execution_contract=fixture["contract"], revision_execution_report=result["revision_execution_report"],
            revision_diff=broken,
        )

    assert caught.value.code == "REVISION_DIFF_INCOMPLETE"


def test_semantic_change_false_rejects_new_proper_noun():
    fixture = _module_fixture()

    with pytest.raises(RevisionPipelineError) as caught:
        run_revision_execution(
            DeterministicRevisionExecutor(reviser_mode="semantic_change"),
            contract=fixture["contract"], rendered_draft=LOCAL_DRAFT,
            authorization=fixture["authorization"], revision_plan=fixture["plan"], audit_report=fixture["report"],
            execution_contract=fixture["execution_contract"], generation_plan=fixture["generation_plan"],
        )

    assert caught.value.code == "REVISION_CONSTRAINT_VIOLATION"


def test_source_excerpt_hash_mismatch_is_rejected():
    fixture = _module_fixture()
    tampered = copy.deepcopy(fixture["contract"])
    tampered["execution_units"][0]["original_excerpt_hash"] = "0" * 64
    tampered["contract_sha256"] = stable_hash({key: value for key, value in tampered.items() if key != "contract_sha256"})

    with pytest.raises(RevisionPipelineError) as caught:
        run_revision_execution(
            DeterministicRevisionExecutor(), contract=tampered, rendered_draft=LOCAL_DRAFT,
            authorization=fixture["authorization"], revision_plan=fixture["plan"], audit_report=fixture["report"],
            execution_contract=fixture["execution_contract"], generation_plan=fixture["generation_plan"],
        )

    assert caught.value.code == "REVISION_SOURCE_HASH_MISMATCH"


def test_character_voice_local_revision_is_span_bounded_and_reaudited():
    fixture = _module_fixture()
    plan = copy.deepcopy(fixture["plan"])
    report = copy.deepcopy(fixture["report"])
    plan["ordered_actions"][0].update({"category": "character", "operation": "improve character voice without changing intent"})
    report["issues"][0]["dimension"] = "character"
    plan_hash = stable_hash(plan)
    authorization = build_revision_authorization(
        task_id=TASK_ID, identity=fixture["identity"], revision_plan=plan,
        revision_plan_sha256=plan_hash, source_rendered_draft_sha256=sha256_text(LOCAL_DRAFT),
        authorized_action_ids=["revision-001"],
    )
    contract = prepare_revision_execution(
        task_id=TASK_ID, identity=fixture["identity"], rendered_draft=LOCAL_DRAFT,
        rendered_draft_sha256=sha256_text(LOCAL_DRAFT), audit_report=report, revision_plan=plan,
        revision_plan_sha256=plan_hash, authorization=authorization,
        execution_contract=fixture["execution_contract"], generation_plan=fixture["generation_plan"],
        writing_context=fixture["writing_context"],
    )

    result = run_revision_execution(
        DeterministicRevisionExecutor(), contract=contract, rendered_draft=LOCAL_DRAFT,
        authorization=authorization, revision_plan=plan, audit_report=report,
        execution_contract=fixture["execution_contract"], generation_plan=fixture["generation_plan"],
    )
    reaudit_input = build_reaudit_input(
        task_id=TASK_ID, original_rendered_draft=LOCAL_DRAFT, revised_draft=result["revised_draft"],
        revision_diff=result["revision_diff"], original_audit_report=report, revision_plan=plan,
        revision_execution_report=result["revision_execution_report"], execution_contract=fixture["execution_contract"],
        generation_plan=fixture["generation_plan"], active_audit_specs={},
    )
    reaudit = run_reaudit(DeterministicRevisionExecutor(), reaudit_input)

    assert result["revision_validation"]["unauthorized_changes"] == 0
    assert validate_reaudit_report(reaudit, reaudit_input)["resolved"] == 1


def test_revision_execution_retry_preserves_attempt_one(tmp_path):
    library = _stopped_task(tmp_path)
    executor = DeterministicRevisionExecutor(fail_stage="reviser", fail_times=1)
    runtime, _ = _revision_runtime(library, executor)
    with pytest.raises(RuntimeOrchestratorError):
        runtime.authorize_revision(TASK_ID, story_id=STORY_ID, authorized_action_ids=["revision-001"])
    root = runtime.store.task_root(STORY_ID, TASK_ID)
    attempt_one = (root / "attempts/revision_execution/attempt-01/attempt.yaml").read_bytes()

    result = runtime.retry(TASK_ID, story_id=STORY_ID, stage="revision_execution")

    assert result["runtime_result"]["task"]["lifecycle"]["status"] == "AWAITING_USER_APPROVAL"
    assert (root / "attempts/revision_execution/attempt-01/attempt.yaml").read_bytes() == attempt_one
    assert (root / "attempts/revision_execution/attempt-02/attempt.yaml").is_file()
    assert executor.calls == ["reviser", "reviser", "reaudit"]


def test_revision_retry_rejects_changed_dependency_hash(tmp_path):
    library = _stopped_task(tmp_path)
    executor = DeterministicRevisionExecutor(fail_stage="reviser", fail_times=1)
    runtime, _ = _revision_runtime(library, executor)
    with pytest.raises(RuntimeOrchestratorError):
        runtime.authorize_revision(TASK_ID, story_id=STORY_ID, authorized_action_ids=["revision-001"])
    value = runtime.store.load(TASK_ID, story_id=STORY_ID)
    task = value["runtime_task"]
    root = runtime.store.task_root(STORY_ID, TASK_ID)
    contract = next(row for row in task["artifacts"] if row["artifact_type"] == "revision_execution_contract")
    (root / contract["path"]).write_bytes(b"changed\n")

    with pytest.raises(RuntimeOrchestratorError) as caught:
        runtime.retry(TASK_ID, story_id=STORY_ID, stage="revision_execution")

    assert caught.value.code == "RUNTIME_RETRY_DEPENDENCY_CHANGED"
    assert not (root / "attempts/revision_execution/attempt-02").exists()


def test_revision_execution_retry_limit_is_two(tmp_path):
    library = _stopped_task(tmp_path)
    executor = DeterministicRevisionExecutor(fail_stage="reviser", fail_times=2)
    runtime, _ = _revision_runtime(library, executor)
    with pytest.raises(RuntimeOrchestratorError):
        runtime.authorize_revision(TASK_ID, story_id=STORY_ID, authorized_action_ids=["revision-001"])
    with pytest.raises(RuntimeOrchestratorError):
        runtime.retry(TASK_ID, story_id=STORY_ID, stage="revision_execution")

    with pytest.raises(RuntimeOrchestratorError) as caught:
        runtime.retry(TASK_ID, story_id=STORY_ID, stage="revision_execution")

    assert caught.value.code == "RUNTIME_RETRY_BLOCKED"


def test_reaudit_requires_resolution_for_every_original_issue():
    fixture = _module_fixture()
    reaudit_input = build_reaudit_input(
        task_id=TASK_ID, original_rendered_draft=LOCAL_DRAFT, revised_draft=LOCAL_DRAFT,
        revision_diff={"entries": []}, original_audit_report=fixture["report"], revision_plan=fixture["plan"],
        revision_execution_report={"executed_action_ids": ["revision-001"]}, execution_contract=fixture["execution_contract"],
        generation_plan=fixture["generation_plan"], active_audit_specs={},
    )
    report = {
        "metadata": {"task_id": TASK_ID, "round": 1},
        "original_issue_resolutions": [], "new_issues": [],
        "regression_checks": {"unauthorized_changes": False, "preservation_violations": False, "new_regressions": False},
        "release_decision": {"release_allowed": True},
    }

    with pytest.raises(RevisionPipelineError) as caught:
        validate_reaudit_report(report, reaudit_input)

    assert caught.value.code == "REVISION_REAUDIT_FAILED"


def test_reaudit_records_new_issue_with_revision_provenance():
    fixture = _module_fixture()
    reaudit_input = build_reaudit_input(
        task_id=TASK_ID, original_rendered_draft=LOCAL_DRAFT, revised_draft=LOCAL_DRAFT,
        revision_diff={"entries": []}, original_audit_report=fixture["report"], revision_plan=fixture["plan"],
        revision_execution_report={"executed_action_ids": ["revision-001"]}, execution_contract=fixture["execution_contract"],
        generation_plan=fixture["generation_plan"], active_audit_specs={},
    )
    executor = DeterministicRevisionExecutor(reaudit_mode="new_issue")
    report = run_reaudit(executor, reaudit_input)

    validation = validate_reaudit_report(report, reaudit_input)

    assert validation["new_issues"] == 1
    assert validation["release_allowed"] is False
    assert report["new_issues"][0]["introduced_by_revision"] is True


def test_reaudit_round_two_is_forbidden():
    fixture = _module_fixture()
    reaudit_input = build_reaudit_input(
        task_id=TASK_ID, original_rendered_draft=LOCAL_DRAFT, revised_draft=LOCAL_DRAFT,
        revision_diff={"entries": []}, original_audit_report=fixture["report"], revision_plan=fixture["plan"],
        revision_execution_report={}, execution_contract=fixture["execution_contract"],
        generation_plan=fixture["generation_plan"], active_audit_specs={},
    )
    reaudit_input["round"] = 2

    with pytest.raises(RevisionPipelineError) as caught:
        run_reaudit(DeterministicRevisionExecutor(), reaudit_input)

    assert caught.value.code == "REVISION_REQUIRES_FURTHER_ACTION"
