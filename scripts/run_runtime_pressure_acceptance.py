from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

import yaml

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from novel_rag.codex_executor import CodexStageExecutor
from novel_rag.layout import runtime_task_root
from novel_rag.runtime import (
    RuntimeErrorCode,
    RuntimeOrchestrator,
    RuntimeOrchestratorError,
    RuntimeState,
    RuntimeStore,
    RuntimeTaskLock,
    new_runtime_task,
    transition_task,
    validate_transition,
)
from novel_rag.runtime_pipeline import ExistingPipelineRuntimeDriver
from novel_rag.runtime_service import RuntimeService
from scripts.run_codex_self_e2e import (
    CHAPTER,
    STORY_ID,
    TIMELINE_ID,
    VOLUME,
    CliRecorder,
    compare_manifests,
    initialize_fixture,
    planning_request,
    production_manifest,
    runtime_not_indexed,
)
from tests.runtime_support import DeterministicRuntimeDriver, prepare_library, runtime_request


PRESSURE_ROOT = WORKSPACE_ROOT / "tests" / "runtime" / "runtime-pressure"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_yaml(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(value, allow_unicode=True, sort_keys=False, width=150), encoding="utf-8")


def stable_tree(root: Path) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    if not root.exists():
        return rows
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        data = path.read_bytes()
        rows[path.relative_to(root).as_posix()] = {
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "mtime_ns": path.stat().st_mtime_ns,
        }
    return rows


def exception_value(exc: BaseException) -> dict[str, Any]:
    value = {"type": type(exc).__name__, "message": str(exc)}
    if isinstance(exc, RuntimeOrchestratorError):
        value["runtime_error"] = exc.as_dict()["runtime_error"]
    return value


class CaseRunner:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.results: dict[str, dict[str, Any]] = {}

    def run(self, name: str, function: Callable[[Path], Mapping[str, Any]]) -> None:
        case_root = self.root / "cases" / name
        case_root.mkdir(parents=True, exist_ok=False)
        started = now()
        try:
            evidence = copy.deepcopy(dict(function(case_root)))
            result = {"case": name, "status": "PASS", "started_at": started, "finished_at": now(), "evidence": evidence}
        except Exception as exc:
            result = {
                "case": name,
                "status": "FAIL",
                "started_at": started,
                "finished_at": now(),
                "failure": exception_value(exc),
                "traceback": traceback.format_exc(),
            }
        self.results[name] = result
        write_yaml(case_root / "result.yaml", result)


def _library(case_root: Path, stories: tuple[str, ...] = ("codex-e2e-fixture",)) -> Path:
    library = case_root / "library"
    for story in stories:
        (library / "stories" / story / "runtime").mkdir(parents=True, exist_ok=True)
    return library


def _reset_failed_as_running(runtime: RuntimeOrchestrator, task_id: str, story: str, state: RuntimeState, stage: str) -> None:
    value = runtime.store.load(task_id, story_id=story)
    task = value["runtime_task"]
    task["lifecycle"]["status"] = state.value
    task["lifecycle"]["current_stage"] = stage
    task["lifecycle"]["completed_at"] = None
    task["last_error"] = None
    task["stop"] = {"reason": None, "stage": None, "code": None}
    runtime.store.commit({"runtime_task": task})


def case_state_machine(case_root: Path) -> Mapping[str, Any]:
    value = new_runtime_task(runtime_request("pressure-state-machine"))
    validator = {"status": "passed"}
    legal = [
        (RuntimeState.PLANNING, "planning", None),
        (RuntimeState.RULER_RUNNING, "ruler", None),
        (RuntimeState.RULER_VALIDATED, "ruler", validator),
        (RuntimeState.JUDGMENT_RUNNING, "judgment", None),
        (RuntimeState.PLAN_VALIDATED, "judgment", validator),
        (RuntimeState.SKELETON_RUNNING, "generator_skeleton", None),
        (RuntimeState.SKELETON_COVERAGE_VALIDATING, "generator_skeleton_coverage", None),
        (RuntimeState.SKELETON_VALIDATED, "generator_skeleton", validator),
        (RuntimeState.RENDERING_RUNNING, "generator_rendering", None),
        (RuntimeState.RENDERING_COVERAGE_VALIDATING, "generator_rendering_coverage", None),
        (RuntimeState.RENDERING_VALIDATED, "generator_rendering", validator),
        (RuntimeState.AUDIT_RUNNING, "audit", None),
        (RuntimeState.AUDIT_REPORT_VALIDATED, "audit", validator),
        (RuntimeState.REVISION_PLAN_VALIDATED, "revision_plan", validator),
        (RuntimeState.STOP_BEFORE_REVISION, "stop_before_revision", None),
    ]
    states = [RuntimeState.CREATED.value]
    for target, stage, result in legal:
        value = transition_task(value, target, stage=stage, validator_result=result)
        states.append(target.value)
    invalid = [
        (RuntimeState.CREATED, RuntimeState.AUDIT_RUNNING),
        (RuntimeState.PLAN_VALIDATED, RuntimeState.STOP_BEFORE_REVISION),
        (RuntimeState.RENDERING_RUNNING, RuntimeState.PLAN_VALIDATED),
    ]
    errors = []
    for current, target in invalid:
        try:
            validate_transition(current, target)
        except RuntimeOrchestratorError as exc:
            errors.append({"from": current.value, "to": target.value, "code": exc.code})
    if len(errors) != 3 or any(row["code"] != RuntimeErrorCode.INVALID_STATE_TRANSITION.value for row in errors):
        raise AssertionError(errors)
    return {"legal_states": states, "invalid_transitions": errors}


def case_resume_plan(case_root: Path) -> Mapping[str, Any]:
    library = _library(case_root)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver(fail_stage="generator_skeleton"))
    try:
        runtime.start(runtime_request("pressure-plan-resume"))
    except RuntimeOrchestratorError:
        pass
    _reset_failed_as_running(runtime, "pressure-plan-resume", STORY_ID, RuntimeState.SKELETON_RUNNING, "generator_skeleton")
    driver = DeterministicRuntimeDriver()
    runtime.driver = driver
    result = runtime.resume("pressure-plan-resume", story_id=STORY_ID)
    if driver.calls != ["generator_skeleton", "generator_rendering", "audit", "revision_plan"]:
        raise AssertionError(driver.calls)
    return {"resume_calls": driver.calls, "skipped_model_calls": {"outline": 0, "ruler": 0, "judgment": 0}, "terminal": result["runtime_result"]["task"]["lifecycle"]["status"]}


def case_resume_rendering(case_root: Path) -> Mapping[str, Any]:
    library = _library(case_root)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver(fail_stage="audit"))
    try:
        runtime.start(runtime_request("pressure-rendering-resume"))
    except RuntimeOrchestratorError:
        pass
    _reset_failed_as_running(runtime, "pressure-rendering-resume", STORY_ID, RuntimeState.AUDIT_RUNNING, "audit")
    driver = DeterministicRuntimeDriver()
    runtime.driver = driver
    result = runtime.resume("pressure-rendering-resume", story_id=STORY_ID)
    if driver.calls != ["audit", "revision_plan"]:
        raise AssertionError(driver.calls)
    return {"resume_calls": driver.calls, "skipped_model_calls": {"outline": 0, "ruler": 0, "judgment": 0, "skeleton": 0, "rendering": 0}, "terminal": result["runtime_result"]["task"]["lifecycle"]["status"]}


def case_terminal_noop(case_root: Path) -> Mapping[str, Any]:
    library = _library(case_root)
    driver = DeterministicRuntimeDriver()
    runtime = RuntimeOrchestrator(library, driver)
    runtime.start(runtime_request("pressure-terminal-noop"))
    root = runtime.store.task_root(STORY_ID, "pressure-terminal-noop")
    before = stable_tree(root)
    calls = len(driver.calls)
    result = runtime.resume("pressure-terminal-noop", story_id=STORY_ID)
    after = stable_tree(root)
    if before != after or len(driver.calls) != calls or not result["runtime_result"].get("already_at_terminal_boundary"):
        raise AssertionError("terminal resume mutated task or called driver")
    return {"already_at_terminal_boundary": True, "model_calls": 0, "artifact_mutation": 0}


def case_artifact_hash(case_root: Path) -> Mapping[str, Any]:
    library = _library(case_root)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver(fail_stage="generator_skeleton"))
    try:
        runtime.start(runtime_request("pressure-artifact-hash"))
    except RuntimeOrchestratorError:
        pass
    _reset_failed_as_running(runtime, "pressure-artifact-hash", STORY_ID, RuntimeState.SKELETON_RUNNING, "generator_skeleton")
    value = runtime.store.load("pressure-artifact-hash", story_id=STORY_ID)
    task = value["runtime_task"]
    artifact = next(row for row in task["artifacts"] if row["artifact_type"] == "generation_plan")
    path = runtime.store.task_root(STORY_ID, "pressure-artifact-hash") / artifact["path"]
    original = path.read_bytes()
    path.write_bytes(original + b"\ntampered: true\n")
    calls_before = len(runtime.driver.calls)
    try:
        runtime.resume("pressure-artifact-hash", story_id=STORY_ID)
    except RuntimeOrchestratorError as exc:
        if exc.code != RuntimeErrorCode.ARTIFACT_HASH_MISMATCH.value:
            raise AssertionError(f"expected RUNTIME_ARTIFACT_HASH_MISMATCH, got {exc.code}") from exc
        if len(runtime.driver.calls) != calls_before or path.read_bytes() == original:
            raise AssertionError("tampered artifact was overwritten or execution continued")
        return {"error_code": exc.code, "artifact_overwritten": False, "continued": False}
    raise AssertionError("tampered artifact was accepted")


def case_checkpoint_identity(case_root: Path) -> Mapping[str, Any]:
    library = _library(case_root)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver())
    task = runtime.start(runtime_request("pressure-identity"))["runtime_result"]["task"]
    checkpoint = task["checkpoints"][-1]
    results = []
    for key, value in (("story_id", "story-b"), ("timeline_id", "alternate"), ("task_id", "other-task")):
        altered = copy.deepcopy(task)
        altered["identity"][key] = value
        altered["identity_sha256"] = hashlib.sha256(json.dumps(altered["identity"], ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")).hexdigest()
        try:
            runtime.store.validate_checkpoint({"runtime_task": altered}, checkpoint)
        except RuntimeOrchestratorError as exc:
            results.append({"identity_field": key, "code": exc.code})
    if len(results) != 3 or any(row["code"] != RuntimeErrorCode.CHECKPOINT_INVALID.value for row in results):
        raise AssertionError(results)
    return {"identity_mismatches": results}


def case_retry_isolation(case_root: Path) -> Mapping[str, Any]:
    library = _library(case_root)
    driver = DeterministicRuntimeDriver(fail_stage="audit", fail_times=1)
    runtime = RuntimeOrchestrator(library, driver)
    try:
        runtime.start(runtime_request("pressure-retry-isolation"))
    except RuntimeOrchestratorError:
        pass
    root = runtime.store.task_root(STORY_ID, "pressure-retry-isolation")
    attempt_one = (root / "attempts" / "audit" / "attempt-01" / "attempt.yaml").read_bytes()
    result = runtime.retry("pressure-retry-isolation", story_id=STORY_ID, stage="audit")
    task = result["runtime_result"]["task"]
    audit_artifacts = [row for row in task["artifacts"] if row["stage"] == "audit" and row["artifact_type"] == "audit_report"]
    if (root / "attempts" / "audit" / "attempt-01" / "attempt.yaml").read_bytes() != attempt_one:
        raise AssertionError("attempt-01 overwritten")
    if not (root / "attempts" / "audit" / "attempt-02" / "attempt.yaml").is_file() or audit_artifacts[-1]["attempt"] != 2:
        raise AssertionError("validated canonical audit artifact not bound to attempt-02")
    return {"attempt_01_preserved": True, "attempt_02_created": True, "canonical_attempt": audit_artifacts[-1]["attempt"]}


def case_retry_dependency(case_root: Path) -> Mapping[str, Any]:
    library = _library(case_root)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver(fail_stage="audit"))
    try:
        runtime.start(runtime_request("pressure-retry-dependency"))
    except RuntimeOrchestratorError:
        pass
    task = runtime.store.load("pressure-retry-dependency", story_id=STORY_ID)["runtime_task"]
    rendered = next(row for row in task["artifacts"] if row["artifact_type"] == "rendered_draft")
    path = runtime.store.task_root(STORY_ID, "pressure-retry-dependency") / rendered["path"]
    path.write_bytes(path.read_bytes() + b"tampered")
    calls_before = len(runtime.driver.calls)
    try:
        runtime.retry("pressure-retry-dependency", story_id=STORY_ID, stage="audit")
    except RuntimeOrchestratorError as exc:
        if exc.code != RuntimeErrorCode.RETRY_DEPENDENCY_CHANGED.value or len(runtime.driver.calls) != calls_before:
            raise
        return {"error_code": exc.code, "retry_continued": False}
    raise AssertionError("retry accepted a changed dependency")


def case_concurrent_lock(case_root: Path) -> Mapping[str, Any]:
    library = _library(case_root)
    driver = DeterministicRuntimeDriver()
    runtime = RuntimeOrchestrator(library, driver)
    runtime.store.create(new_runtime_task(runtime_request("pressure-lock")))
    root = runtime.store.task_root(STORY_ID, "pressure-lock")
    before = stable_tree(root)
    first = RuntimeTaskLock(root)
    first.acquire()
    try:
        try:
            runtime.resume("pressure-lock", story_id=STORY_ID)
        except RuntimeOrchestratorError as exc:
            if exc.code != RuntimeErrorCode.TASK_LOCKED.value:
                raise
            code = exc.code
        else:
            raise AssertionError("second owner acquired task lock")
    finally:
        first.release()
    after = stable_tree(root)
    # lock.yaml is expected to appear and disappear; canonical task/artifact data must not change.
    canonical_before = {key: value for key, value in before.items() if key != "lock.yaml"}
    canonical_after = {key: value for key, value in after.items() if key != "lock.yaml"}
    if canonical_before != canonical_after or driver.calls:
        raise AssertionError("locked resume mutated canonical task or called driver")
    return {"winner_count": 1, "loser_code": code, "duplicate_calls": 0, "duplicate_artifacts": 0}


def _crash_case(case_root: Path, mode: str) -> Mapping[str, Any]:
    library = _library(case_root)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver(fail_stage="generator_skeleton"))
    task_id = f"pressure-crash-{mode}"
    try:
        runtime.start(runtime_request(task_id))
    except RuntimeOrchestratorError:
        pass
    _reset_failed_as_running(runtime, task_id, STORY_ID, RuntimeState.SKELETON_RUNNING, "generator_skeleton")
    root = runtime.store.task_root(STORY_ID, task_id)
    attempt = root / "attempts" / "generator_skeleton" / "attempt-01"
    artifact_root = root / "artifacts" / "generator_skeleton" / "attempt-01"
    artifact_root.mkdir(parents=True, exist_ok=True)
    (artifact_root / "uncommitted.yaml").write_text("uncommitted: true\n", encoding="utf-8")
    if mode in {"after_validator", "before_state_commit"}:
        (attempt / "uncommitted-validation.yaml").write_text("status: passed\n", encoding="utf-8")
    if mode == "before_state_commit":
        (root / "checkpoints" / "uncommitted.yaml").write_text("checkpoint:\n  state: SKELETON_VALIDATED\n", encoding="utf-8")
        (root / "artifacts.yaml").write_text("artifacts:\n- artifact_id: uncommitted\n", encoding="utf-8")
    committed_before = runtime.store.load(task_id, story_id=STORY_ID)["runtime_task"]["checkpoints"][-1]["state"]
    driver = DeterministicRuntimeDriver()
    runtime.driver = driver
    result = runtime.resume(task_id, story_id=STORY_ID)
    task = result["runtime_result"]["task"]
    if committed_before != RuntimeState.PLAN_VALIDATED.value or driver.calls[0] != "generator_skeleton":
        raise AssertionError("resume did not use the last atomic commit")
    if any(row.get("artifact_id") == "uncommitted" for row in task["artifacts"]):
        raise AssertionError("uncommitted artifact was promoted")
    return {"crash_window": mode, "last_atomic_commit": committed_before, "resume_first_stage": driver.calls[0], "terminal": task["lifecycle"]["status"]}


def case_cancel(case_root: Path) -> Mapping[str, Any]:
    library = _library(case_root)
    runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver(fail_stage="audit"))
    try:
        runtime.start(runtime_request("pressure-cancel"))
    except RuntimeOrchestratorError:
        pass
    _reset_failed_as_running(runtime, "pressure-cancel", STORY_ID, RuntimeState.AUDIT_RUNNING, "audit")
    root = runtime.store.task_root(STORY_ID, "pressure-cancel")
    before = {key: value for key, value in stable_tree(root).items() if key.startswith(("artifacts/", "attempts/", "checkpoints/"))}
    cancelled = runtime.cancel("pressure-cancel", story_id=STORY_ID)["runtime_task"]
    after = {key: value for key, value in stable_tree(root).items() if key.startswith(("artifacts/", "attempts/", "checkpoints/"))}
    try:
        runtime.resume("pressure-cancel", story_id=STORY_ID)
    except RuntimeOrchestratorError as exc:
        code = exc.code
    else:
        raise AssertionError("cancelled task resumed")
    if cancelled["lifecycle"]["status"] != RuntimeState.CANCELLED.value or before != after or code != RuntimeErrorCode.CANCELLED.value:
        raise AssertionError("cancel contract failed")
    return {"status": cancelled["lifecycle"]["status"], "evidence_preserved": True, "resume_code": code}


def case_read_only_and_cleanup(case_root: Path) -> Mapping[str, Any]:
    library = _library(case_root)
    driver = DeterministicRuntimeDriver(fail_stage="audit")
    runtime = RuntimeOrchestrator(library, driver)
    try:
        runtime.start(runtime_request("pressure-read-only"))
    except RuntimeOrchestratorError:
        pass
    root = runtime.store.task_root(STORY_ID, "pressure-read-only")
    before = stable_tree(root)
    calls = len(driver.calls)
    inspection = runtime.inspect("pressure-read-only", story_id=STORY_ID)["runtime_inspection"]
    listed = runtime.list(story_id=STORY_ID, status=RuntimeState.FAILED.value)["runtime_tasks"]
    cleanup = runtime.cleanup(story_id=STORY_ID, dry_run=True)["runtime_cleanup"]
    after = stable_tree(root)
    if before != after or len(driver.calls) != calls or len(listed) != 1 or not cleanup["dry_run"]:
        raise AssertionError("read-only operation mutated runtime")
    return {"inspect_status": inspection["status"], "list_count": len(listed), "filters": ["story", "status"], "cleanup_dry_run": True, "mutations": 0, "model_calls": 0, "candidates": cleanup["candidates"]}


def case_isolation(case_root: Path) -> Mapping[str, Any]:
    library = _library(case_root, ("story-a", "story-b"))
    runtime_a = RuntimeOrchestrator(library, DeterministicRuntimeDriver())
    runtime_b = RuntimeOrchestrator(library, DeterministicRuntimeDriver())
    task_a = runtime_a.start(runtime_request("pressure-story-a", story_id="story-a"))["runtime_result"]["task"]
    task_b = runtime_b.start(runtime_request("pressure-story-b", story_id="story-b"))["runtime_result"]["task"]
    ids_a = {row["artifact_id"] for row in task_a["artifacts"]}
    ids_b = {row["artifact_id"] for row in task_b["artifacts"]}
    if ids_a & ids_b:
        raise AssertionError("cross-story artifact ids overlap")
    foreign = copy.deepcopy(task_a["artifacts"][0])
    try:
        runtime_b.store.verify_artifact({"runtime_task": task_b}, foreign)
    except RuntimeOrchestratorError as exc:
        rejection = exc.code
    else:
        raise AssertionError("story-b accepted story-a artifact")
    return {"story_a_artifacts": len(ids_a), "story_b_artifacts": len(ids_b), "cross_story_reuse": 0, "foreign_read_rejected": rejection, "checkpoint_roots_distinct": runtime_a.store.task_root("story-a", "pressure-story-a") != runtime_b.store.task_root("story-b", "pressure-story-b")}


DETERMINISTIC_CASES: tuple[tuple[str, Callable[[Path], Mapping[str, Any]]], ...] = (
    ("state-machine", case_state_machine),
    ("resume-plan-validated", case_resume_plan),
    ("resume-rendering-validated", case_resume_rendering),
    ("terminal-resume-noop", case_terminal_noop),
    ("artifact-hash-integrity", case_artifact_hash),
    ("checkpoint-identity", case_checkpoint_identity),
    ("retry-isolation", case_retry_isolation),
    ("retry-dependency-protection", case_retry_dependency),
    ("concurrent-lock", case_concurrent_lock),
    ("crash-after-artifact-before-validator", lambda root: _crash_case(root, "after_artifact")),
    ("crash-after-validator-before-checkpoint", lambda root: _crash_case(root, "after_validator")),
    ("crash-before-state-commit", lambda root: _crash_case(root, "before_state_commit")),
    ("cancel", case_cancel),
    ("inspect-list-cleanup", case_read_only_and_cleanup),
    ("isolation", case_isolation),
)


def run_real(attempt_root: Path, pressure_id: str, model: str, reasoning_effort: str, timeout: int) -> dict[str, Any]:
    root = attempt_root / "real"
    for name in ("outline", "logs", "runtime"):
        (root / name).mkdir(parents=True, exist_ok=True)
    library = root / "fixture-library"
    index_root = library / "index"
    recorder = CliRecorder(library, index_root, root / "logs" / "cli")
    initialize_fixture(root, recorder)
    task_id = f"runtime-pressure-test-{pressure_id}"
    run_id = f"runtime-pressure-{pressure_id}"
    executors: list[CodexStageExecutor] = []

    def factory(current_task: str, story_id: str):
        executor = CodexStageExecutor(
            workspace_root=WORKSPACE_ROOT,
            artifacts_root=runtime_task_root(library, story_id, current_task) / "provider-calls",
            model=model,
            reasoning_effort=reasoning_effort,
            timeout_seconds=timeout,
        )
        executors.append(executor)
        return ExistingPipelineRuntimeDriver(library, index_root, executor)

    service = RuntimeService(library, factory)
    request = planning_request()
    request["request_id"] = task_id
    request["task_id"] = task_id
    result = service.start(request, run_id=run_id, executor={"provider": "codex", "model": model, "reasoning_effort": reasoning_effort})
    task = result["runtime_result"]["task"]
    inspection = service.inspect(task_id, story_id=STORY_ID)["runtime_inspection"]
    task_root = runtime_task_root(library, STORY_ID, task_id)
    before = stable_tree(task_root)
    calls_before = sum(len(executor.records) for executor in executors)
    factories_before = len(executors)
    resume = service.resume(task_id, story_id=STORY_ID)
    after = stable_tree(task_root)
    calls_after = sum(len(executor.records) for executor in executors)
    evidence = {
        "task_id": task_id,
        "run_id": run_id,
        "terminal_state": task["lifecycle"]["status"],
        "inspect_state": inspection["status"],
        "model_calls": calls_before,
        "model_stages": [record.stage for executor in executors for record in executor.records],
        "resume_model_calls": calls_after - calls_before,
        "resume_factory_calls": len(executors) - factories_before,
        "resume_artifact_mutations": 0 if before == after else 1,
        "already_at_terminal_boundary": resume["runtime_result"].get("already_at_terminal_boundary"),
        "runtime_not_indexed": runtime_not_indexed(index_root),
        "production_write_allowed": inspection["production_write_allowed"],
    }
    required = (
        evidence["terminal_state"] == RuntimeState.STOP_BEFORE_REVISION.value,
        evidence["inspect_state"] == RuntimeState.STOP_BEFORE_REVISION.value,
        evidence["resume_model_calls"] == 0,
        evidence["resume_factory_calls"] == 0,
        evidence["resume_artifact_mutations"] == 0,
        evidence["already_at_terminal_boundary"] is True,
        evidence["runtime_not_indexed"]["passed"] is True,
        evidence["production_write_allowed"] is False,
    )
    if not all(required):
        raise AssertionError(evidence)
    write_yaml(root / "result.yaml", {"status": "PASS", **evidence})
    return evidence


def main() -> int:
    parser = argparse.ArgumentParser(description="Runtime Orchestrator deterministic failure injection and recovery acceptance")
    parser.add_argument("--id", required=True)
    parser.add_argument("--attempt", required=True)
    parser.add_argument("--real", action="store_true")
    parser.add_argument("--model", default="gpt-5.6-sol")
    parser.add_argument("--reasoning-effort", default="high")
    parser.add_argument("--stage-timeout", type=int, default=900)
    args = parser.parse_args()
    pressure_root = (PRESSURE_ROOT / args.id).resolve()
    pressure_root.relative_to(WORKSPACE_ROOT.resolve())
    attempt_root = pressure_root / args.attempt
    if attempt_root.exists():
        raise FileExistsError(attempt_root)
    attempt_root.mkdir(parents=True)
    before = production_manifest()
    write_yaml(attempt_root / "production-manifest-before.yaml", before)
    runner = CaseRunner(attempt_root / "deterministic")
    runner.root.mkdir(parents=True)
    for name, function in DETERMINISTIC_CASES:
        runner.run(name, function)
    deterministic_pass = all(row["status"] == "PASS" for row in runner.results.values())
    real: dict[str, Any] | None = None
    real_failure: dict[str, Any] | None = None
    if args.real and deterministic_pass:
        try:
            real = run_real(attempt_root, args.id, args.model, args.reasoning_effort, args.stage_timeout)
        except Exception as exc:
            real_failure = exception_value(exc)
            write_yaml(attempt_root / "real" / "failure.yaml", {"status": "FAIL", "failure": real_failure, "traceback": traceback.format_exc()})
    after = production_manifest()
    difference = compare_manifests(before, after)
    write_yaml(attempt_root / "production-manifest-after.yaml", after)
    write_yaml(attempt_root / "production-manifest-diff.yaml", difference)
    status = "PASS" if deterministic_pass and (not args.real or real is not None) and difference["unchanged"] else "FAIL"
    report = {
        "runtime_pressure_test": {
            "id": args.id,
            "attempt": args.attempt,
            "status": status,
            "created_at": now(),
            "deterministic": {
                "case_count": len(runner.results),
                "passed": sum(row["status"] == "PASS" for row in runner.results.values()),
                "failed": [name for name, row in runner.results.items() if row["status"] != "PASS"],
                "results": runner.results,
            },
            "real_requested": args.real,
            "real": real,
            "real_failure": real_failure,
            "production_manifest": difference,
            "restrictions": {"pipeline_modified": False, "generator_contract_modified": False, "audit_contract_modified": False, "reviser_implemented": False, "writeback_implemented": False},
        }
    }
    write_yaml(attempt_root / "runtime-pressure-report.yaml", report)
    write_yaml(pressure_root / "latest.yaml", {"latest_attempt": args.attempt, "status": status, "report": str(attempt_root / "runtime-pressure-report.yaml")})
    print(yaml.safe_dump({
        "status": status,
        "id": args.id,
        "attempt": args.attempt,
        "deterministic_passed": report["runtime_pressure_test"]["deterministic"]["passed"],
        "deterministic_failed": report["runtime_pressure_test"]["deterministic"]["failed"],
        "real": real,
        "real_failure": real_failure,
        "production_unchanged": difference["unchanged"],
        "report": str(attempt_root / "runtime-pressure-report.yaml"),
    }, allow_unicode=True, sort_keys=False, width=160).rstrip())
    return 0 if status == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
