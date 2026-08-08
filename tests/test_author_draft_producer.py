from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from typing import Any, Mapping

import pytest

from novel_rag.drafts import build_approval_request, validate_approval_request
from novel_rag.gui_middleware.editor_workspace import EditorWorkspaceDraftStore
from novel_rag.runtime import (
    RuntimeOrchestrator,
    RuntimeOrchestratorError,
    RuntimeStore,
    StageOutcome,
    _artifact_map,
    new_runtime_task,
    runtime_snapshot,
)
from novel_rag.writeback_runtime import CanonicalWritebackManager
from tests.runtime_support import DeterministicRuntimeDriver, STAGE_ARTIFACTS, prepare_library, runtime_request
from tests.writeback_support import STORY_ID as WRITEBACK_STORY_ID, TASK_ID as WRITEBACK_TASK_ID, awaiting_approval_task


class ReleaseDriver(DeterministicRuntimeDriver):
    def execute(self, stage_id: str, task: Mapping[str, Any], artifacts: Mapping[str, Mapping[str, Any]], attempt_root: Path) -> StageOutcome:
        if stage_id == "audit":
            self.calls.append(stage_id)
            validation = {"status": "passed", "release_allowed": True}
            return StageOutcome(
                artifacts={
                    "audit_input": {"audit_input": "full"},
                    "audit_report": {"release_decision": {"release_allowed": True}},
                    "audit_report_validation": validation,
                },
                validation=validation,
            )
        if stage_id == "audit_approval_gate":
            self.calls.append(stage_id)
            active = task["active_draft"]
            request = build_approval_request(
                task_id=str(task["task_id"]),
                active_draft=active,
                release_evidence={
                    "kind": "full_audit",
                    "artifact_id": artifacts["audit_report"]["artifact_id"],
                    "sha256": artifacts["audit_report"]["sha256"],
                    "release_allowed": True,
                },
                supporting_artifact_ids=[artifacts["audit_report_validation"]["artifact_id"]],
            )
            validation = validate_approval_request(request, task_id=str(task["task_id"]), active_draft=active)
            return StageOutcome({"approval_request": request}, validation)
        return super().execute(stage_id, task, artifacts, attempt_root)


def _sandbox(name: str) -> tuple[Path, Path]:
    root = Path.cwd() / ".test-tmp" / f"{name}-{uuid.uuid4().hex}"
    return root, prepare_library(root)


def _active(task: Mapping[str, Any]) -> Mapping[str, Any]:
    value = task.get("active_draft")
    assert isinstance(value, Mapping)
    return value


def test_author_edit_from_stop_is_immutable_full_audit_and_idempotent():
    root, library = _sandbox("author-edit-stop")
    try:
        driver = DeterministicRuntimeDriver()
        runtime = RuntimeOrchestrator(library, driver)
        first = runtime.start(runtime_request("author-stop"))["runtime_result"]["task"]
        assert first["lifecycle"]["status"] == "STOP_BEFORE_REVISION"
        base = dict(_active(first))
        snapshot = runtime_snapshot({"runtime_task": first})["runtime_snapshot"]
        old_rows = {row["artifact_id"]: row for row in first["artifacts"]}
        old_bytes = {
            artifact_id: (runtime.store.task_root("codex-e2e-fixture", "author-stop") / row["path"]).read_bytes()
            for artifact_id, row in old_rows.items()
        }
        request = dict(
            command_id="edit-command-1",
            expected_snapshot_token=snapshot["snapshot_token"],
            base_artifact_id=base["artifact_id"],
            base_draft_sha256=base["sha256"],
            edited_content="# author rewrote the whole draft\r\nsecond line\r\n",
            story_id="codex-e2e-fixture",
            timeline_id="main",
        )
        result = runtime.submit_author_edit("author-stop", **request)
        task = result["runtime_result"]["task"]
        active = _active(task)
        assert task["lifecycle"]["status"] == "STOP_BEFORE_REVISION"
        assert active["producer"] == "author"
        assert active["artifact_type"] == "author_edited_draft"
        assert active["base_artifact_id"] == base["artifact_id"]
        assert driver.calls.count("audit") == 2
        assert len([row for row in task["artifacts"] if row["artifact_type"] == "author_edited_draft"]) == 1
        assert len([row for row in task["artifacts"] if row["artifact_type"] == "author-edit-diff"]) == 1
        invalidated = {value for row in task["artifact_invalidations"] for value in row["invalidated_artifact_ids"]}
        assert any(old_rows[value]["artifact_type"] == "audit_report" for value in invalidated)
        assert any(old_rows[value]["artifact_type"] == "revision_plan" for value in invalidated)
        for artifact_id, content in old_bytes.items():
            row = old_rows[artifact_id]
            assert (runtime.store.task_root("codex-e2e-fixture", "author-stop") / row["path"]).read_bytes() == content

        replay = runtime.submit_author_edit("author-stop", **request)
        assert replay["idempotent_replay"] is True
        persisted = runtime.store.load("author-stop", story_id="codex-e2e-fixture")["runtime_task"]
        assert len([row for row in persisted["artifacts"] if row["artifact_type"] == "author_edited_draft"]) == 1

        with pytest.raises(RuntimeOrchestratorError) as stale:
            runtime.submit_author_edit("author-stop", **{**request, "command_id": "edit-command-2"})
        assert stale.value.code == "AUTHOR_EDIT_BASE_STALE"
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_author_edit_from_approval_branches_without_fake_revision_plan_and_approves_exact_sha():
    root, library = _sandbox("author-edit-approval")
    try:
        driver = ReleaseDriver()
        runtime = RuntimeOrchestrator(library, driver)
        first = runtime.start(runtime_request("author-approval"))["runtime_result"]["task"]
        assert first["lifecycle"]["status"] == "AWAITING_USER_APPROVAL"
        assert not [row for row in first["artifacts"] if row["artifact_type"] == "revision_plan"]
        base = dict(_active(first))
        token = runtime_snapshot({"runtime_task": first})["runtime_snapshot"]["snapshot_token"]
        result = runtime.submit_author_edit(
            "author-approval", command_id="edit-approval-1", expected_snapshot_token=token,
            base_artifact_id=base["artifact_id"], base_draft_sha256=base["sha256"],
            edited_content="# approved author text\n", story_id="codex-e2e-fixture", timeline_id="main",
        )
        task = result["runtime_result"]["task"]
        active = dict(_active(task))
        assert task["lifecycle"]["status"] == "AWAITING_USER_APPROVAL"
        assert active["producer"] == "author"
        assert driver.calls.count("audit") == 2
        assert not [row for row in task["artifacts"] if row["artifact_type"] == "revision_plan"]
        manager = CanonicalWritebackManager(library, library / "index")
        with pytest.raises(RuntimeOrchestratorError) as stale_approval:
            manager.approve("author-approval", draft_sha256=base["sha256"], story_id="codex-e2e-fixture")
        assert stale_approval.value.code == "APPROVAL_DRAFT_HASH_MISMATCH"
        approved = manager.approve(
            "author-approval", draft_sha256=active["sha256"], story_id="codex-e2e-fixture"
        )
        assert approved["runtime_result"]["approved_draft_sha256"] == active["sha256"]
        persisted = runtime.store.load("author-approval", story_id="codex-e2e-fixture")["runtime_task"]
        approval = runtime.store.read_artifact(
            {"runtime_task": persisted}, _artifact_map(persisted)["approval"]
        )
        assert approval["approved_draft_artifact"]["artifact_id"] == active["artifact_id"]
        assert approval["approved_draft_artifact"]["producer"] == "author"
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_author_edit_illegal_state_and_command_reuse_conflict():
    root, library = _sandbox("author-edit-illegal")
    try:
        store = RuntimeStore(library)
        store.create(new_runtime_task(runtime_request("author-created")))
        runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver())
        with pytest.raises(RuntimeOrchestratorError) as illegal:
            runtime.submit_author_edit(
                "author-created", command_id="illegal-1", expected_snapshot_token="stale",
                base_artifact_id="missing", base_draft_sha256="0" * 64, edited_content="text",
                story_id="codex-e2e-fixture", timeline_id="main",
            )
        assert illegal.value.code == "RUNTIME_INVALID_STATE_TRANSITION"

        task = runtime.start(runtime_request("author-conflict"))["runtime_result"]["task"]
        base = dict(_active(task))
        token = runtime_snapshot({"runtime_task": task})["runtime_snapshot"]["snapshot_token"]
        common = dict(
            command_id="conflict-1", expected_snapshot_token=token,
            base_artifact_id=base["artifact_id"], base_draft_sha256=base["sha256"],
            edited_content="first", story_id="codex-e2e-fixture", timeline_id="main",
        )
        runtime.submit_author_edit("author-conflict", **common)
        with pytest.raises(RuntimeOrchestratorError) as conflict:
            runtime.submit_author_edit("author-conflict", **{**common, "edited_content": "different"})
        assert conflict.value.code == "COMMAND_ID_REUSE_CONFLICT"
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_audit_retry_reuses_committed_author_artifact():
    root, library = _sandbox("author-edit-retry")
    try:
        driver = DeterministicRuntimeDriver()
        runtime = RuntimeOrchestrator(library, driver)
        task = runtime.start(runtime_request("author-retry"))["runtime_result"]["task"]
        base = dict(_active(task))
        token = runtime_snapshot({"runtime_task": task})["runtime_snapshot"]["snapshot_token"]
        driver.fail_stage = "audit"
        driver.fail_times = 2
        with pytest.raises(RuntimeOrchestratorError):
            runtime.submit_author_edit(
                "author-retry", command_id="retry-1", expected_snapshot_token=token,
                base_artifact_id=base["artifact_id"], base_draft_sha256=base["sha256"],
                edited_content="author survives audit crash", story_id="codex-e2e-fixture", timeline_id="main",
            )
        failed = runtime.store.load("author-retry", story_id="codex-e2e-fixture")["runtime_task"]
        author_rows = [row for row in failed["artifacts"] if row["artifact_type"] == "author_edited_draft"]
        assert len(author_rows) == 1
        author_id, author_sha = author_rows[0]["artifact_id"], author_rows[0]["sha256"]
        driver.fail_stage = None
        resumed = runtime.retry("author-retry", stage="audit", story_id="codex-e2e-fixture")["runtime_result"]["task"]
        rows = [row for row in resumed["artifacts"] if row["artifact_type"] == "author_edited_draft"]
        assert [(row["artifact_id"], row["sha256"]) for row in rows] == [(author_id, author_sha)]
        assert _active(resumed)["artifact_id"] == author_id
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_author_draft_writeback_uses_exact_content_without_producer_branching():
    root = Path.cwd() / ".test-tmp" / f"author-writeback-{uuid.uuid4().hex}"
    try:
        library, index, _, _ = awaiting_approval_task(root)
        runtime = RuntimeOrchestrator(library, ReleaseDriver(), index_root=index)
        before = runtime.store.load(WRITEBACK_TASK_ID, story_id=WRITEBACK_STORY_ID)["runtime_task"]
        assert before["active_draft"]["producer"] == "reviser"
        base = dict(before["active_draft"])
        token = runtime_snapshot({"runtime_task": before})["runtime_snapshot"]["snapshot_token"]
        author_content = "作者最终正文。\n第二段是精确批准内容。\n"
        edited = runtime.submit_author_edit(
            WRITEBACK_TASK_ID,
            command_id="author-writeback-edit-1",
            expected_snapshot_token=token,
            base_artifact_id=base["artifact_id"],
            base_draft_sha256=base["sha256"],
            edited_content=author_content,
            story_id=WRITEBACK_STORY_ID,
            timeline_id="main",
        )["runtime_result"]["task"]
        invalidated = {value for row in edited["artifact_invalidations"] for value in row["invalidated_artifact_ids"]}
        by_id = {row["artifact_id"]: row for row in edited["artifacts"]}
        assert {"revision_authorization", "reaudit_report", "approval_request"} <= {by_id[value]["artifact_type"] for value in invalidated}
        active = dict(edited["active_draft"])
        manager = CanonicalWritebackManager(library, index)
        manager.approve(WRITEBACK_TASK_ID, draft_sha256=active["sha256"], story_id=WRITEBACK_STORY_ID)
        result = manager.writeback(WRITEBACK_TASK_ID, story_id=WRITEBACK_STORY_ID)
        assert result["runtime_result"]["status"] == "WRITEBACK_COMMITTED"
        history_files = list((library / "stories" / WRITEBACK_STORY_ID / "history").rglob("*.yaml"))
        prose = next(value for value in (path.read_text(encoding="utf-8") for path in history_files) if "作者最终正文" in value)
        assert "第二段是精确批准内容" in prose
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_editor_autosave_never_crosses_runtime_boundary():
    root, library = _sandbox("author-autosave")
    try:
        runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver())
        task = runtime.start(runtime_request("author-autosave"))["runtime_result"]["task"]
        active_before = dict(task["active_draft"])
        artifact_ids_before = [row["artifact_id"] for row in task["artifacts"]]
        attempts_before = dict(task["attempts"])
        store = EditorWorkspaceDraftStore(library / "workspace" / "editor-drafts")
        saved = store.save(
            story_id="codex-e2e-fixture", timeline_id="main", task_id="author-autosave",
            base_artifact_id=active_before["artifact_id"], base_sha256=active_before["sha256"],
            editor_content="autosaved but not submitted",
        )["editor_workspace_draft"]
        assert saved["runtime_artifact"] is False
        assert saved["audited"] is False
        assert saved["indexed"] is False
        assert saved["production_effect"] is False
        after = runtime.store.load("author-autosave", story_id="codex-e2e-fixture")["runtime_task"]
        assert after["active_draft"] == active_before
        assert [row["artifact_id"] for row in after["artifacts"]] == artifact_ids_before
        assert after["attempts"] == attempts_before
    finally:
        shutil.rmtree(root, ignore_errors=True)


@pytest.mark.parametrize("failure_point", ["author", "diff", "invalidation", "checkpoint", "advance"])
def test_author_submission_failure_points_reconcile_without_duplicate_artifacts(failure_point: str):
    root, library = _sandbox(f"author-failure-{failure_point}")
    try:
        runtime = RuntimeOrchestrator(library, DeterministicRuntimeDriver())
        task_id = f"author-failure-{failure_point}"
        task = runtime.start(runtime_request(task_id))["runtime_result"]["task"]
        base = dict(task["active_draft"])
        token = runtime_snapshot({"runtime_task": task})["runtime_snapshot"]["snapshot_token"]
        request = dict(
            command_id=f"command-{failure_point}", expected_snapshot_token=token,
            base_artifact_id=base["artifact_id"], base_draft_sha256=base["sha256"],
            edited_content=f"author content for {failure_point}", story_id="codex-e2e-fixture", timeline_id="main",
        )
        original_write = runtime.store.write_artifact
        original_checkpoint = runtime.store.checkpoint
        original_advance = runtime._advance

        if failure_point in {"author", "diff", "invalidation"}:
            target = {"author": "author_edited_draft", "diff": "author-edit-diff", "invalidation": "artifact_invalidation"}[failure_point]

            def interrupted_write(*args: Any, **kwargs: Any):
                if kwargs.get("artifact_type") == target:
                    raise OSError(f"simulated {failure_point} interruption")
                return original_write(*args, **kwargs)

            runtime.store.write_artifact = interrupted_write  # type: ignore[method-assign]
        elif failure_point == "checkpoint":
            runtime.store.checkpoint = lambda *args, **kwargs: (_ for _ in ()).throw(OSError("simulated checkpoint interruption"))  # type: ignore[method-assign]
        else:
            runtime._advance = lambda value: (_ for _ in ()).throw(OSError("simulated post-commit interruption"))  # type: ignore[method-assign]

        with pytest.raises(OSError):
            runtime.submit_author_edit(task_id, **request)

        runtime.store.write_artifact = original_write  # type: ignore[method-assign]
        runtime.store.checkpoint = original_checkpoint  # type: ignore[method-assign]
        runtime._advance = original_advance  # type: ignore[method-assign]
        reconciled = runtime.submit_author_edit(task_id, **request)
        persisted = runtime.store.load(task_id, story_id="codex-e2e-fixture")["runtime_task"]
        assert persisted["active_draft"]["producer"] == "author"
        assert len([row for row in persisted["artifacts"] if row["artifact_type"] == "author_edited_draft"]) == 1
        assert len([row for row in persisted["artifacts"] if row["artifact_type"] == "author-edit-diff"]) == 1
        assert len([row for row in persisted["artifacts"] if row["artifact_type"] == "artifact_invalidation"]) == 1
        if failure_point == "advance":
            assert reconciled["idempotent_replay"] is True
    finally:
        shutil.rmtree(root, ignore_errors=True)
