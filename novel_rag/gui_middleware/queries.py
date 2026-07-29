from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

import yaml

from ..layout import story_root
from ..runtime import RuntimeOrchestratorError, _safe_child
from .capabilities import project_capabilities
from .contracts import (
    ApprovalView,
    BookHomeView,
    BookshelfView,
    ChapterDirectoryView,
    ChapterWorkspaceView,
    ReviewView,
    RevisionView,
    TaskSnapshotView,
    WritebackView,
)
from .errors import GuiMiddlewareError
from .presentation import display_status, production_effect, working_status
from .scope_guard import ScopeGuard
from .snapshot import content_reference


_CHAPTER_PART = re.compile(r"^(?:chapter-)?(\d+)$")
_VOLUME_PART = re.compile(r"^(?:volume-)?(\d+)$")


def _read_mapping(path: Path) -> dict[str, Any]:
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    return dict(value) if isinstance(value, Mapping) else {}


class GuiQueryService:
    def __init__(self, library_root: Path, runtime_service: Any, *, summary_root: Path | None = None, developer_mode: bool = False) -> None:
        self.library_root = library_root.resolve()
        self.runtime_service = runtime_service
        self.summary_root = (summary_root or (self.library_root / "runtime" / "gui-published-summaries")).resolve()
        self.developer_mode = developer_mode
        self.scope = ScopeGuard(self.library_root)

    def _artifact_value(self, story_id: str, timeline_id: str, task_id: str, artifact_type: str) -> tuple[dict[str, Any], Any]:
        task = self.scope.task(story_id, timeline_id, task_id)
        record = self.scope.artifact_type(story_id, timeline_id, task_id, artifact_type)
        root = self.scope.store.task_root(story_id, task_id)
        path = _safe_child(root / str(record["path"]), root)
        data = path.read_text(encoding="utf-8")
        if path.suffix in {".yaml", ".yml"}:
            value: Any = yaml.safe_load(data)
        elif path.suffix == ".json":
            value = json.loads(data)
        else:
            value = data
        return record, value

    def list_books(self) -> dict[str, Any]:
        """Read only the global registry and disposable summaries; never story DBs."""
        rows = _read_mapping(self.library_root / "registry" / "stories.yaml").get("stories", [])
        books: list[dict[str, Any]] = []
        for value in rows if isinstance(rows, list) else []:
            if not isinstance(value, Mapping) or not value.get("story_id"):
                continue
            row = dict(value)
            summary = _read_mapping(self.summary_root / f"{row['story_id']}.yaml")
            row["published_summary"] = summary.get("published_summary") if summary else None
            row["summary_stale"] = bool(summary.get("published_summary", {}).get("stale", True)) if summary else True
            books.append(row)
        return BookshelfView(books=tuple(books), generated_at=datetime.now(timezone.utc).isoformat()).as_dict()

    def get_book_home(self, story_id: str) -> dict[str, Any]:
        story = self.scope.story(story_id)
        timeline_rows = _read_mapping(story_root(self.library_root, story_id) / "registry" / "timelines.yaml").get("timelines", [])
        summary = _read_mapping(self.summary_root / f"{story_id}.yaml").get("published_summary")
        return BookHomeView(
            story=story,
            timelines=tuple(dict(row) for row in timeline_rows if isinstance(row, Mapping)),
            published_summary=dict(summary) if isinstance(summary, Mapping) else None,
        ).as_dict()

    def list_chapters(self, story_id: str, timeline_id: str) -> dict[str, Any]:
        self.scope.timeline(story_id, timeline_id)
        root = story_root(self.library_root, story_id)
        coordinates: set[tuple[int, int]] = set()
        history = root / "history"
        if history.is_dir():
            for path in history.glob("volume-*/chapter-*/*"):
                if not path.is_file():
                    continue
                volume_match = _VOLUME_PART.match(path.parents[1].name)
                chapter_match = _CHAPTER_PART.match(path.parent.name)
                if volume_match and chapter_match:
                    coordinates.add((int(volume_match.group(1)), int(chapter_match.group(1))))
        for row in self.runtime_service.list(story_id=story_id).get("runtime_tasks", []):
            coordinate = row.get("coordinate", {})
            if coordinate.get("timeline_id") == timeline_id and isinstance(coordinate.get("volume"), int) and isinstance(coordinate.get("chapter"), int):
                coordinates.add((coordinate["volume"], coordinate["chapter"]))
        chapters: list[dict[str, Any]] = []
        for volume, chapter in sorted(coordinates):
            canonical = any((history / f"volume-{volume:02d}" / f"chapter-{chapter:03d}").glob("*.yaml"))
            try:
                active = self.runtime_service.active_task(story_id=story_id, timeline_id=timeline_id, volume=volume, chapter=chapter)["active_task"]
                active_id = active.get("task_id")
                state = self.runtime_service.snapshot(active_id, story_id=story_id)["runtime_snapshot"].get("state") if active_id else None
            except RuntimeOrchestratorError as exc:
                if exc.code != "ACTIVE_TASK_AMBIGUOUS":
                    raise
                active_id, state = None, "UNKNOWN"
            current_working = working_status(state) if state else ("idle" if canonical else "outline_only")
            chapters.append({
                "volume": volume,
                "chapter": chapter,
                "canonical_status": "committed" if canonical else "none",
                "working_status": current_working,
                "display_status": display_status("committed" if canonical else "none", current_working),
                "active_task_id": active_id,
            })
        return ChapterDirectoryView(story_id=story_id, timeline_id=timeline_id, chapters=tuple(chapters)).as_dict()

    def get_task_snapshot(self, story_id: str, timeline_id: str, task_id: str) -> dict[str, Any]:
        task = self.scope.task(story_id, timeline_id, task_id)
        identity = task["identity"]
        snapshot = self.runtime_service.snapshot(task_id, story_id=story_id)["runtime_snapshot"]
        active = self.runtime_service.active_task(
            story_id=story_id,
            timeline_id=timeline_id,
            volume=identity.get("volume"),
            chapter=identity.get("chapter"),
            scene=identity.get("scene"),
        )["active_task"]
        return TaskSnapshotView(
            story_id=story_id,
            timeline_id=timeline_id,
            task_id=task_id,
            active_task_id=active.get("task_id"),
            runtime_state=str(snapshot.get("state") or "UNKNOWN"),
            checkpoint=snapshot.get("checkpoint"),
            artifacts=dict(snapshot.get("artifact_identities", {})),
            runtime_capabilities=project_capabilities(list(snapshot.get("capabilities", []))),
            snapshot_token=str(snapshot.get("snapshot_token") or ""),
            production_effect=production_effect(snapshot.get("production_effect")),
            updated_at=snapshot.get("updated_at"),
        ).as_dict()

    def get_chapter_workspace(
        self,
        story_id: str,
        timeline_id: str,
        volume: int,
        chapter: int,
        *,
        selected_task_id: str | None = None,
    ) -> dict[str, Any]:
        story = self.scope.story(story_id)
        timeline = self.scope.timeline(story_id, timeline_id)
        active = self.runtime_service.active_task(story_id=story_id, timeline_id=timeline_id, volume=volume, chapter=chapter)["active_task"]
        active_id = active.get("task_id")
        task_history = tuple(
            {
                "task_id": row.get("task_id"),
                "status": row.get("status"),
                "current_stage": row.get("current_stage"),
                "updated_at": row.get("updated_at"),
                "is_active": row.get("task_id") == active_id,
            }
            for row in self.runtime_service.list(story_id=story_id).get("runtime_tasks", [])
            if row.get("coordinate", {}).get("timeline_id") == timeline_id
            and row.get("coordinate", {}).get("volume") == volume
            and row.get("coordinate", {}).get("chapter") == chapter
        )
        selected_id = selected_task_id or active_id
        snapshot: dict[str, Any] | None = None
        if selected_id:
            selected_task = self.scope.task(story_id, timeline_id, selected_id)
            identity = selected_task.get("identity", {})
            if identity.get("volume") != volume or identity.get("chapter") != chapter:
                raise GuiMiddlewareError("TASK_SCOPE_MISMATCH", "所选任务不属于当前章节。")
            snapshot = self.get_task_snapshot(story_id, timeline_id, selected_id)
        history_root = story_root(self.library_root, story_id) / "history" / f"volume-{volume:02d}" / f"chapter-{chapter:03d}"
        canonical = history_root.is_dir() and any(history_root.glob("*.yaml"))
        current_working = working_status(snapshot.get("runtime_state")) if snapshot else ("idle" if canonical else "outline_only")
        artifacts = snapshot.get("artifacts", {}) if snapshot else {}
        draft = content_reference(selected_id, artifacts.get("revised_draft") or artifacts.get("rendered_draft")) if selected_id and (artifacts.get("revised_draft") or artifacts.get("rendered_draft")) else {}
        return ChapterWorkspaceView(
            story=story,
            timeline=timeline,
            chapter={"volume": volume, "chapter": chapter},
            canonical_status="committed" if canonical else "none",
            working_status=current_working,
            display_status=display_status("committed" if canonical else "none", current_working),
            active_task_id=active_id,
            selected_task_id=selected_id,
            task_history=task_history,
            outline={"status": "available" if (story_root(self.library_root, story_id) / "outline").exists() else "unknown"},
            draft=draft,
            review={"available": "audit_report" in artifacts},
            revision={"available": "revision_plan" in artifacts},
            approval={"available": "approval" in artifacts, "awaiting": snapshot.get("runtime_state") == "AWAITING_USER_APPROVAL" if snapshot else False},
            available_actions=tuple(snapshot.get("runtime_capabilities", ())) if selected_id == active_id and snapshot else (),
            snapshot_token=snapshot.get("snapshot_token") if snapshot else None,
            production_effect=snapshot.get("production_effect", production_effect(None)) if snapshot else production_effect(None),
            developer_available=self.developer_mode,
        ).as_dict()

    def get_review_view(self, story_id: str, timeline_id: str, task_id: str) -> dict[str, Any]:
        record, value = self._artifact_value(story_id, timeline_id, task_id, "audit_report")
        report = value if isinstance(value, Mapping) else {}
        issues = report.get("issues", []) if isinstance(report.get("issues"), list) else []
        summary = {
            "status": record.get("status"),
            "sha256": record.get("sha256"),
            "result": report.get("result") or report.get("status"),
            "issue_count": len(issues),
            "issues": tuple(dict(row) for row in issues if isinstance(row, Mapping)),
        }
        return ReviewView(task_id=task_id, audit=summary, content_ref=content_reference(task_id, record)["content_ref"]).as_dict()

    def get_revision_view(self, story_id: str, timeline_id: str, task_id: str) -> dict[str, Any]:
        task = self.scope.task(story_id, timeline_id, task_id)
        by_type = {row.get("artifact_type"): row for row in task.get("artifacts", []) if isinstance(row, Mapping)}
        plan = by_type.get("revision_plan", {})
        draft = by_type.get("rendered_draft", {})
        authorization = by_type.get("revision_authorization")
        actions: tuple[dict[str, Any], ...] = ()
        if plan:
            _, value = self._artifact_value(story_id, timeline_id, task_id, "revision_plan")
            if isinstance(value, Mapping):
                rows = value.get("actions", [])
                actions = tuple(dict(row) for row in rows if isinstance(row, Mapping)) if isinstance(rows, list) else ()
        return RevisionView(task_id=task_id, draft_sha256=draft.get("sha256"), revision_plan_sha256=plan.get("sha256"), actions=actions, authorization=content_reference(task_id, authorization) if authorization else None).as_dict()

    def get_approval_view(self, story_id: str, timeline_id: str, task_id: str) -> dict[str, Any]:
        task = self.scope.task(story_id, timeline_id, task_id)
        by_type = {row.get("artifact_type"): row for row in task.get("artifacts", []) if isinstance(row, Mapping)}
        revised = by_type.get("revised_draft", {})
        approval = by_type.get("approval", {})
        approval_id = None
        if approval:
            _, value = self._artifact_value(story_id, timeline_id, task_id, "approval")
            approval_id = value.get("approval_id") if isinstance(value, Mapping) else None
        return ApprovalView(task_id=task_id, revised_draft_sha256=revised.get("sha256"), approval_id=approval_id, ready=task.get("lifecycle", {}).get("status") == "AWAITING_USER_APPROVAL").as_dict()

    def get_writeback_view(self, story_id: str, timeline_id: str, task_id: str) -> dict[str, Any]:
        snapshot = self.get_task_snapshot(story_id, timeline_id, task_id)
        artifacts = snapshot.get("artifacts", {})
        return WritebackView(
            task_id=task_id,
            preview=content_reference(task_id, artifacts["writeback_preview"]) if "writeback_preview" in artifacts else None,
            state_delta=content_reference(task_id, artifacts["state_delta_proposal"]) if "state_delta_proposal" in artifacts else None,
            production_effect=snapshot["production_effect"],
        ).as_dict()

    def get_content(self, story_id: str, timeline_id: str, task_id: str, artifact_id: str) -> dict[str, Any]:
        allowed = {"rendered_draft", "revised_draft", "skeleton_draft"}
        task = self.scope.task(story_id, timeline_id, task_id)
        record = self.scope.artifact(story_id, timeline_id, task_id, artifact_id)
        if record.get("artifact_type") not in allowed:
            raise GuiMiddlewareError("CONTENT_REF_FORBIDDEN", "该内容只能通过对应的审阅视图或开发者诊断读取。")
        root = self.scope.store.task_root(story_id, task_id)
        path = _safe_child(root / str(record["path"]), root)
        return {
            "schema_version": "gui-content-v1.0",
            "task_id": task["task_id"],
            "artifact_id": artifact_id,
            "artifact_type": record.get("artifact_type"),
            "sha256": record.get("sha256"),
            "content": path.read_text(encoding="utf-8"),
        }
