from __future__ import annotations

import copy
import sqlite3
from pathlib import Path

import pytest
import yaml

from novel_rag.runtime import RuntimeOrchestratorError, RuntimeState
from novel_rag.writeback import (
    SimulatedWritebackCrash,
    canonicalize_prose,
    production_manifest,
    validate_state_delta_proposal,
)
from novel_rag.writeback_runtime import CanonicalWritebackManager
from tests.writeback_support import (
    STORY_ID,
    TASK_ID,
    approved_draft_hash,
    awaiting_approval_task,
    full_state_delta_proposal,
    latest_artifact,
)


def _manager(library: Path, index: Path) -> CanonicalWritebackManager:
    return CanonicalWritebackManager(library, index)


def _approve(manager: CanonicalWritebackManager, runtime) -> str:
    digest = approved_draft_hash(runtime)
    result = manager.approve(TASK_ID, story_id=STORY_ID, draft_sha256=digest)
    assert result["runtime_result"]["status"] == "USER_APPROVED"
    return digest


def test_approval_is_exact_hash_bound_and_cannot_be_inferred(tmp_path):
    library, index, runtime, _ = awaiting_approval_task(tmp_path)
    manager = _manager(library, index)
    with pytest.raises(RuntimeOrchestratorError) as caught:
        manager.approve(TASK_ID, story_id=STORY_ID, draft_sha256="0" * 64)
    assert caught.value.code == "APPROVAL_DRAFT_HASH_MISMATCH"
    task = runtime.store.load(TASK_ID, story_id=STORY_ID)["runtime_task"]
    assert task["lifecycle"]["status"] == "AWAITING_USER_APPROVAL"
    digest = _approve(manager, runtime)
    task = runtime.store.load(TASK_ID, story_id=STORY_ID)["runtime_task"]
    approval = manager._read_artifact(task, latest_artifact(task, "approval"))
    assert approval["approved_draft_sha256"] == digest
    assert approval["approval_type"] == "exact_artifact"
    assert approval["production_write_authorized"] is True
    assert approval["canonical_hash_policy"] == "utf-8-lf-final-newline-v1"


def test_dry_run_has_zero_production_mutations_and_stale_target_is_rejected(tmp_path):
    library, index, runtime, paths = awaiting_approval_task(tmp_path, with_state=True)
    manager = _manager(library, index)
    _approve(manager, runtime)
    proposal = full_state_delta_proposal(runtime, paths)
    before = production_manifest(library, index, STORY_ID)
    result = manager.dry_run(TASK_ID, story_id=STORY_ID, state_delta_proposal=proposal)
    after = production_manifest(library, index, STORY_ID)
    assert result["runtime_result"]["status"] == "WRITEBACK_VALIDATED"
    assert result["runtime_result"]["preview"]["production_mutations"] == 0
    assert result["runtime_result"]["preview"]["model_calls"] == 0
    assert result["runtime_result"]["preview"]["production_files"]["delete"] == []
    assert before == after
    paths["character"].write_text(paths["character"].read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(RuntimeOrchestratorError) as caught:
        manager.writeback(TASK_ID, story_id=STORY_ID)
    assert caught.value.code == "WRITEBACK_DEPENDENCY_CHANGED"
    task = runtime.store.load(TASK_ID, story_id=STORY_ID)["runtime_task"]
    assert task["lifecycle"]["status"] == "WRITEBACK_VALIDATED"


def test_dry_run_allows_an_unchanged_preexisting_validation_issue(tmp_path):
    library, index, runtime, _ = awaiting_approval_task(tmp_path)
    invalid = library / "stories" / STORY_ID / "history" / "preexisting-invalid.yaml"
    invalid.write_text("{}\n", encoding="utf-8")
    manager = _manager(library, index)
    _approve(manager, runtime)
    result = manager.dry_run(TASK_ID, story_id=STORY_ID)
    assert result["runtime_result"]["status"] == "WRITEBACK_VALIDATED"
    assert result["runtime_result"]["preview"]["production_mutations"] == 0


def test_approval_becomes_stale_if_approved_artifact_changes(tmp_path):
    library, index, runtime, _ = awaiting_approval_task(tmp_path)
    manager = _manager(library, index)
    _approve(manager, runtime)
    task = runtime.store.load(TASK_ID, story_id=STORY_ID)["runtime_task"]
    revised = latest_artifact(task, "revised_draft")
    revised_path = runtime.store.task_root(STORY_ID, TASK_ID) / str(revised["path"])
    revised_path.write_text(revised_path.read_text(encoding="utf-8") + "tampered", encoding="utf-8")
    with pytest.raises(RuntimeOrchestratorError) as caught:
        manager.prepare(TASK_ID, story_id=STORY_ID)
    assert caught.value.code == "APPROVAL_STALE"
    task = runtime.store.load(TASK_ID, story_id=STORY_ID)["runtime_task"]
    assert task["lifecycle"]["status"] == "FAILED"


def test_unrelated_production_change_after_dry_run_blocks_commit(tmp_path):
    library, index, runtime, _ = awaiting_approval_task(tmp_path)
    manager = _manager(library, index)
    _approve(manager, runtime)
    manager.dry_run(TASK_ID, story_id=STORY_ID)
    unrelated = library / "stories" / STORY_ID / "canon" / "concurrent-note.txt"
    unrelated.write_text("concurrent production change\n", encoding="utf-8")
    with pytest.raises(RuntimeOrchestratorError) as caught:
        manager.writeback(TASK_ID, story_id=STORY_ID)
    assert caught.value.code == "WRITEBACK_PRODUCTION_CHANGED"


def test_canonical_writeback_commits_all_scopes_index_last_and_is_idempotent(tmp_path):
    library, index, runtime, paths = awaiting_approval_task(tmp_path, with_state=True)
    manager = _manager(library, index)
    draft_hash = _approve(manager, runtime)
    proposal = full_state_delta_proposal(runtime, paths)
    result = manager.writeback(TASK_ID, story_id=STORY_ID, state_delta_proposal=proposal)
    assert result["runtime_result"]["status"] == "WRITEBACK_COMMITTED"
    assert result["runtime_result"]["verification"]["unexpected_changes"] == []
    assert result["runtime_result"]["verification"]["runtime_artifact_indexed"] == 0
    assert result["runtime_result"]["verification"]["isolation"]["cross_story_leaks"] == 0
    task = runtime.store.load(TASK_ID, story_id=STORY_ID)["runtime_task"]
    plan = manager._read_artifact(task, latest_artifact(task, "writeback_plan"))
    assert [row["type"] for row in plan["operations"]] == [
        "canonical_prose", "history", "character_state", "world_state", "outline_progress", "production_index"
    ]
    assert plan["operations"][-1]["type"] == "production_index"
    canonical_path = library / str(plan["operations"][0]["target"])
    canonical = yaml.safe_load(canonical_path.read_text(encoding="utf-8"))
    revised_record = latest_artifact(task, "revised_draft")
    revised = (runtime.store.task_root(STORY_ID, TASK_ID) / str(revised_record["path"])).read_text(encoding="utf-8")
    assert canonical["content"] == canonicalize_prose(revised)
    assert canonical["metadata"]["source_draft_sha256"] == draft_hash
    assert yaml.safe_load(paths["character"].read_text(encoding="utf-8"))["character_state"]["mental"]["dominant_emotions"] == ["reassured"]
    assert yaml.safe_load(paths["world"].read_text(encoding="utf-8"))["world_state"]["timeline_position"] == "after greeting"
    assert yaml.safe_load(paths["outline"].read_text(encoding="utf-8"))["metadata"]["execution_status"] == "committed"
    assert (library / "stories" / STORY_ID / "history" / "events" / "greeting-event.yaml").is_file()
    connection = sqlite3.connect(index / "stories" / f"{STORY_ID}.db")
    try:
        rows = connection.execute("SELECT source_file, story_id FROM documents").fetchall()
    finally:
        connection.close()
    assert any(Path(row[0]).resolve() == canonical_path.resolve() for row in rows)
    assert all(row[1] == STORY_ID for row in rows)
    resumed = runtime.resume(TASK_ID, story_id=STORY_ID)
    second = manager.writeback(TASK_ID, story_id=STORY_ID)
    assert resumed["runtime_result"]["already_committed"] is True
    assert second["runtime_result"]["already_committed"] is True
    assert second["runtime_result"]["production_mutations"] == 0
    assert second["runtime_result"]["model_calls"] == 0
    assert second["runtime_result"]["duplicate_history_events"] == 0


def test_crash_after_canonical_prose_is_rolled_back_on_resume(tmp_path):
    library, index, runtime, _ = awaiting_approval_task(tmp_path)
    manager = _manager(library, index)
    _approve(manager, runtime)
    before = production_manifest(library, index, STORY_ID)
    with pytest.raises(SimulatedWritebackCrash):
        manager.writeback(TASK_ID, story_id=STORY_ID, simulate_crash_after=1)
    task = runtime.store.load(TASK_ID, story_id=STORY_ID)["runtime_task"]
    assert task["lifecycle"]["status"] == "WRITEBACK_COMMITTING"
    with pytest.raises(RuntimeOrchestratorError) as caught:
        runtime.resume(TASK_ID, story_id=STORY_ID)
    assert caught.value.code == "WRITEBACK_TRANSACTION_FAILED"
    after = production_manifest(library, index, STORY_ID)
    assert after == before
    task = runtime.store.load(TASK_ID, story_id=STORY_ID)["runtime_task"]
    assert task["lifecycle"]["status"] == "FAILED"
    assert task["last_error"]["runtime_error"]["details"]["rollback"]["manifest_restored"] is True


def test_crash_after_all_targets_before_marker_finishes_without_duplicates(tmp_path):
    library, index, runtime, _ = awaiting_approval_task(tmp_path)
    manager = _manager(library, index)
    _approve(manager, runtime)
    manager.dry_run(TASK_ID, story_id=STORY_ID)
    task = runtime.store.load(TASK_ID, story_id=STORY_ID)["runtime_task"]
    plan = manager._read_artifact(task, latest_artifact(task, "writeback_plan"))
    with pytest.raises(SimulatedWritebackCrash):
        manager.writeback(TASK_ID, story_id=STORY_ID, simulate_crash_after=len(plan["operations"]))
    recovered = runtime.resume(TASK_ID, story_id=STORY_ID)
    assert recovered["runtime_result"]["status"] == "WRITEBACK_COMMITTED"
    assert recovered["runtime_result"]["crash_recovery"] == "completed_transaction"
    again = manager.writeback(TASK_ID, story_id=STORY_ID)
    assert again["runtime_result"]["already_committed"] is True
    assert again["runtime_result"]["production_mutations"] == 0


def test_state_delta_evidence_death_and_review_guards(tmp_path):
    library, index, runtime, paths = awaiting_approval_task(tmp_path, with_state=True)
    manager = _manager(library, index)
    digest = _approve(manager, runtime)
    proposal = full_state_delta_proposal(runtime, paths)
    task = runtime.store.load(TASK_ID, story_id=STORY_ID)["runtime_task"]
    draft_record = latest_artifact(task, "revised_draft")
    draft = (runtime.store.task_root(STORY_ID, TASK_ID) / str(draft_record["path"])).read_text(encoding="utf-8")
    unsafe = copy.deepcopy(proposal)
    unsafe["character_state_changes"][0]["after"]["character_state"]["deceased"] = True
    validation = validate_state_delta_proposal(
        unsafe, approved_draft=draft, approved_draft_sha256=digest,
        library_root=library, story_id=STORY_ID, timeline_id="main",
    )
    assert validation["status"] == "failed"
    assert validation["code"] == "WRITEBACK_STATE_DELTA_INVALID"
    review = copy.deepcopy(proposal)
    review["world_state_changes"][0]["requires_review"] = True
    validation = validate_state_delta_proposal(
        review, approved_draft=draft, approved_draft_sha256=digest,
        library_root=library, story_id=STORY_ID, timeline_id="main",
    )
    assert validation["status"] == "failed"
    assert validation["code"] == "WRITEBACK_REVIEW_REQUIRED"
    escaped = copy.deepcopy(proposal)
    escaped["history_events"][0]["target"] = "../outside.yaml"
    validation = validate_state_delta_proposal(
        escaped, approved_draft=draft, approved_draft_sha256=digest,
        library_root=library, story_id=STORY_ID, timeline_id="main",
    )
    assert validation["status"] == "failed"
    assert any(row["code"] == "WRITEBACK_TARGET_UNAUTHORIZED" for row in validation["errors"])


def test_state_machine_forbids_writeback_stage_jumps():
    from novel_rag.runtime import validate_transition
    with pytest.raises(RuntimeOrchestratorError):
        validate_transition(RuntimeState.AWAITING_USER_APPROVAL, RuntimeState.WRITEBACK_COMMITTING, {"status": "passed"})
    with pytest.raises(RuntimeOrchestratorError):
        validate_transition(RuntimeState.USER_APPROVED, RuntimeState.WRITEBACK_COMMITTED, {"status": "passed"})
