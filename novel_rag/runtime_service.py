from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Mapping

from .codex_executor import CodexStageExecutor
from .layout import runtime_task_root
from .runtime import RuntimeOrchestrator, RuntimeOrchestratorError, RuntimeState, RuntimeStore, RuntimeStageDriver
from .runtime_pipeline import ExistingPipelineRuntimeDriver
from .writeback_runtime import CanonicalWritebackManager


DriverFactory = Callable[[str, str], RuntimeStageDriver]


class RuntimeService:
    """Application service boundary; CLI never owns state-machine decisions."""

    def __init__(self, library_root: Path, driver_factory: DriverFactory, *, index_root: Path | None = None) -> None:
        self.library_root = library_root.resolve()
        self.index_root = (index_root or (library_root / "index")).resolve()
        self.driver_factory = driver_factory
        self.store = RuntimeStore(self.library_root)
        self.writeback_manager = CanonicalWritebackManager(self.library_root, self.index_root)

    def _recover_writeback(self, task_id: str, story_id: str) -> dict[str, Any]:
        return self.writeback_manager.recover(task_id, story_id=story_id)

    def start(self, request: Mapping[str, Any], *, run_id: str | None = None, executor: Mapping[str, Any] | None = None) -> dict[str, Any]:
        task_id = str(request.get("task_id") or request.get("request_id") or "")
        story_id = str(request.get("story_id") or "")
        # Detect duplicates before constructing an executor (whose evidence root is
        # itself a filesystem write).
        if task_id and (runtime_task_root(self.library_root, story_id, task_id) / "task.yaml").is_file():
            from .runtime import RuntimeErrorCode
            raise RuntimeOrchestratorError(RuntimeErrorCode.TASK_ALREADY_EXISTS, "runtime task already exists", task_id=task_id)
        return RuntimeOrchestrator(self.library_root, self.driver_factory(task_id, story_id), index_root=self.index_root).start(
            request, run_id=run_id, executor=executor
        )

    def resume(self, task_id: str, *, story_id: str | None = None) -> dict[str, Any]:
        value = self.store.load(task_id, story_id=story_id, recover=False)
        task = value["runtime_task"]
        driver: RuntimeStageDriver
        if not task.get("pending_stage") and task["lifecycle"]["status"] in {
            RuntimeState.STOP_BEFORE_REVISION.value,
            RuntimeState.AWAITING_USER_APPROVAL.value,
            RuntimeState.USER_APPROVED.value,
            RuntimeState.WRITEBACK_PREPARED.value,
            RuntimeState.WRITEBACK_VALIDATED.value,
            RuntimeState.WRITEBACK_COMMITTING.value,
            RuntimeState.WRITEBACK_COMMITTED.value,
        }:
            driver = _ReadOnlyDriver()
        else:
            driver = self.driver_factory(str(task["task_id"]), str(task["identity"]["story_id"]))
        return RuntimeOrchestrator(
            self.library_root,
            driver,
            index_root=self.index_root,
            writeback_recoverer=self._recover_writeback,
        ).resume(task_id, story_id=str(task["identity"]["story_id"]))

    def retry(self, task_id: str, *, stage: str, story_id: str | None = None) -> dict[str, Any]:
        value = self.store.load(task_id, story_id=story_id, recover=False)
        task = value["runtime_task"]
        driver = self.driver_factory(str(task["task_id"]), str(task["identity"]["story_id"]))
        return RuntimeOrchestrator(self.library_root, driver, index_root=self.index_root).retry(task_id, stage=stage, story_id=str(task["identity"]["story_id"]))

    def authorize_revision(
        self,
        task_id: str,
        *,
        authorized_action_ids: list[str],
        story_id: str | None = None,
    ) -> dict[str, Any]:
        value = self.store.load(task_id, story_id=story_id, recover=False)
        task = value["runtime_task"]
        driver = self.driver_factory(str(task["task_id"]), str(task["identity"]["story_id"]))
        return RuntimeOrchestrator(self.library_root, driver, index_root=self.index_root).authorize_revision(
            task_id,
            authorized_action_ids=authorized_action_ids,
            story_id=str(task["identity"]["story_id"]),
        )

    def submit_author_edit(
        self,
        task_id: str,
        *,
        command_id: str,
        expected_snapshot_token: str,
        base_artifact_id: str,
        base_draft_sha256: str,
        edited_content: str,
        story_id: str | None = None,
        timeline_id: str | None = None,
    ) -> dict[str, Any]:
        value = self.store.load(task_id, story_id=story_id, recover=False)
        task = value["runtime_task"]
        driver = self.driver_factory(str(task["task_id"]), str(task["identity"]["story_id"]))
        return RuntimeOrchestrator(self.library_root, driver, index_root=self.index_root).submit_author_edit(
            task_id,
            command_id=command_id,
            expected_snapshot_token=expected_snapshot_token,
            base_artifact_id=base_artifact_id,
            base_draft_sha256=base_draft_sha256,
            edited_content=edited_content,
            story_id=str(task["identity"]["story_id"]),
            timeline_id=timeline_id,
        )

    def active_draft(self, task_id: str, *, story_id: str | None = None) -> dict[str, Any]:
        value = self.store.load(task_id, story_id=story_id, recover=False)
        return self.store.resolve_active_draft(value)

    def approve(self, task_id: str, *, draft_sha256: str, story_id: str | None = None) -> dict[str, Any]:
        return self.writeback_manager.approve(
            task_id, draft_sha256=draft_sha256, story_id=story_id
        )

    def writeback_dry_run(
        self,
        task_id: str,
        *,
        story_id: str | None = None,
        state_delta_proposal: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self.writeback_manager.dry_run(
            task_id, story_id=story_id, state_delta_proposal=state_delta_proposal
        )

    def writeback(
        self,
        task_id: str,
        *,
        story_id: str | None = None,
        state_delta_proposal: Mapping[str, Any] | None = None,
        simulate_crash_after: int | None = None,
    ) -> dict[str, Any]:
        return self.writeback_manager.writeback(
            task_id,
            story_id=story_id,
            state_delta_proposal=state_delta_proposal,
            simulate_crash_after=simulate_crash_after,
        )

    def inspect(self, task_id: str, *, story_id: str | None = None) -> dict[str, Any]:
        return RuntimeOrchestrator(self.library_root, _ReadOnlyDriver(), index_root=self.index_root).inspect(task_id, story_id=story_id)

    def snapshot(self, task_id: str, *, story_id: str | None = None) -> dict[str, Any]:
        return RuntimeOrchestrator(self.library_root, _ReadOnlyDriver(), index_root=self.index_root).snapshot(task_id, story_id=story_id)

    def active_task(
        self,
        *,
        story_id: str,
        timeline_id: str,
        volume: int | None,
        chapter: int | None,
        scene: int | None = None,
    ) -> dict[str, Any]:
        return RuntimeOrchestrator(self.library_root, _ReadOnlyDriver(), index_root=self.index_root).active_task(
            story_id=story_id,
            timeline_id=timeline_id,
            volume=volume,
            chapter=chapter,
            scene=scene,
        )

    def list(self, *, story_id: str | None = None, status: str | None = None) -> dict[str, Any]:
        return RuntimeOrchestrator(self.library_root, _ReadOnlyDriver(), index_root=self.index_root).list(story_id=story_id, status=status)

    def cancel(self, task_id: str, *, story_id: str | None = None) -> dict[str, Any]:
        return RuntimeOrchestrator(self.library_root, _ReadOnlyDriver(), index_root=self.index_root).cancel(task_id, story_id=story_id)

    def cleanup(self, *, story_id: str | None = None, older_than_seconds: int | None = None, dry_run: bool = True) -> dict[str, Any]:
        return RuntimeOrchestrator(self.library_root, _ReadOnlyDriver(), index_root=self.index_root).cleanup(
            story_id=story_id, older_than_seconds=older_than_seconds, dry_run=dry_run
        )


class _ReadOnlyDriver:
    def execute(self, stage_id: str, task: Mapping[str, Any], artifacts: Mapping[str, Mapping[str, Any]], attempt_root: Path):
        raise AssertionError("read-only runtime service operation attempted stage execution")


def codex_runtime_service(
    library_root: Path,
    index_root: Path,
    *,
    workspace_root: Path,
    model: str | None = None,
    reasoning_effort: str | None = None,
    timeout_seconds: int = 900,
    executable: str | None = None,
) -> RuntimeService:
    library = library_root.resolve()
    index = index_root.resolve()
    workspace = workspace_root.resolve()

    def factory(task_id: str, story_id: str) -> RuntimeStageDriver:
        provider_root = runtime_task_root(library, story_id, task_id) / "provider-calls"
        executor = CodexStageExecutor(
            workspace_root=workspace,
            artifacts_root=provider_root,
            model=model,
            reasoning_effort=reasoning_effort,
            timeout_seconds=timeout_seconds,
            executable=executable,
        )
        return ExistingPipelineRuntimeDriver(library, index, executor)

    return RuntimeService(library, factory, index_root=index)
