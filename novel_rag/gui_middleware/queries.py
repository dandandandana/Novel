from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

import yaml

from ..layout import story_root
from ..project_lifecycle import project_initialization_status
from ..runtime import RuntimeOrchestratorError, _safe_child
from .capabilities import project_capabilities
from .contracts import (
    ActionCapability,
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
from .presentation import display_status, production_effect, runtime_progress, working_status
from .scope_guard import ScopeGuard
from .snapshot import content_reference


_CHAPTER_PART = re.compile(r"^(?:chapter-)?(\d+)$")
_VOLUME_PART = re.compile(r"^(?:volume-)?(\d+)$")
_SCENE_PART = re.compile(r"^(?:scene-)?(\d+)$")


def _formal_outline_index(view: Mapping[str, Any] | None) -> dict[str, Any]:
    """Index the authoritative Formal Outline read model without re-reading storage."""

    if not isinstance(view, Mapping):
        return {
            "token": None,
            "documents": (),
            "by_key": {},
            "series": (),
            "chapters": set(),
            "scenes": set(),
        }

    hierarchy = view.get("hierarchy") if isinstance(view.get("hierarchy"), Mapping) else {}
    collected: list[Mapping[str, Any]] = []

    def add_document(value: Any) -> None:
        if isinstance(value, Mapping):
            collected.append(value)

    for row in hierarchy.get("series", ()) if isinstance(hierarchy.get("series"), (list, tuple)) else ():
        add_document(row)
    for volume in hierarchy.get("volumes", ()) if isinstance(hierarchy.get("volumes"), (list, tuple)) else ():
        if not isinstance(volume, Mapping):
            continue
        add_document(volume.get("document"))
        for chapter in volume.get("chapters", ()) if isinstance(volume.get("chapters"), (list, tuple)) else ():
            if not isinstance(chapter, Mapping):
                continue
            add_document(chapter.get("document"))
            for scene in chapter.get("scenes", ()) if isinstance(chapter.get("scenes"), (list, tuple)) else ():
                add_document(scene)
    for chapter in hierarchy.get("orphan_chapters", ()) if isinstance(hierarchy.get("orphan_chapters"), (list, tuple)) else ():
        if not isinstance(chapter, Mapping):
            continue
        add_document(chapter.get("document"))
        for scene in chapter.get("scenes", ()) if isinstance(chapter.get("scenes"), (list, tuple)) else ():
            add_document(scene)
    for scene in hierarchy.get("orphan_scenes", ()) if isinstance(hierarchy.get("orphan_scenes"), (list, tuple)) else ():
        add_document(scene)

    def sort_key(document: Mapping[str, Any]) -> tuple[Any, ...]:
        coordinate = document.get("coordinate") if isinstance(document.get("coordinate"), Mapping) else {}
        level = str(document.get("level") or "")
        return (
            {"series": 0, "volume": 1, "chapter": 2, "scene": 3}.get(level, 9),
            int(coordinate.get("volume")) if isinstance(coordinate.get("volume"), int) else -1,
            int(coordinate.get("chapter")) if isinstance(coordinate.get("chapter"), int) else -1,
            int(coordinate.get("scene")) if isinstance(coordinate.get("scene"), int) else -1,
            str(document.get("document_id") or ""),
        )

    unique: dict[str, Mapping[str, Any]] = {}
    for document in sorted(collected, key=sort_key):
        document_id = str(document.get("document_id") or "")
        if document_id and document_id not in unique:
            unique[document_id] = document
    documents = tuple(unique.values())

    def coordinate(document: Mapping[str, Any]) -> tuple[int | None, int | None, int | None]:
        raw = document.get("coordinate") if isinstance(document.get("coordinate"), Mapping) else {}
        values = []
        for key in ("volume", "chapter", "scene"):
            value = raw.get(key)
            values.append(value if isinstance(value, int) and not isinstance(value, bool) else None)
        return tuple(values)  # type: ignore[return-value]

    by_key: dict[tuple[str, int | None, int | None, int | None], Mapping[str, Any]] = {}
    chapters: set[tuple[int, int]] = set()
    scenes: set[tuple[int, int, int]] = set()
    series: list[Mapping[str, Any]] = []
    for document in documents:
        level = str(document.get("level") or "")
        volume, chapter, scene = coordinate(document)
        by_key.setdefault((level, volume, chapter, scene), document)
        if level == "series":
            series.append(document)
        elif level == "chapter" and volume is not None and chapter is not None:
            chapters.add((volume, chapter))
        elif level == "scene" and volume is not None and chapter is not None and scene is not None:
            scenes.add((volume, chapter, scene))
            chapters.add((volume, chapter))
    return {
        "token": str(view.get("outline_snapshot_token") or "") or None,
        "documents": documents,
        "by_key": by_key,
        "series": tuple(series),
        "chapters": chapters,
        "scenes": scenes,
    }


def _outline_document_identity(document: Mapping[str, Any]) -> dict[str, Any]:
    """Expose only authoritative identity metadata; never leak source paths."""

    return {
        key: document.get(key)
        for key in (
            "level", "document_id", "document_key", "version", "document_sha256", "coordinate", "title",
        )
        if key in document
    }


def _outline_target_projection(
    index: Mapping[str, Any],
    *,
    volume: int,
    chapter: int,
    scene: int | None,
    active_task_id: str | None,
    active_task_blocked: bool = False,
) -> dict[str, Any]:
    by_key = index.get("by_key", {})
    series = tuple(index.get("series", ()))
    volume_document = by_key.get(("volume", volume, None, None))
    chapter_document = by_key.get(("chapter", volume, chapter, None))
    scene_document = by_key.get(("scene", volume, chapter, scene)) if scene is not None else None
    token = index.get("token")
    target_exists = chapter_document is not None if scene is None else scene_document is not None
    documents = [*series]
    if volume_document is not None:
        documents.append(volume_document)
    if chapter_document is not None:
        documents.append(chapter_document)
    if scene_document is not None:
        documents.append(scene_document)
    identities = tuple(_outline_document_identity(document) for document in documents)
    missing_stack = not series or volume_document is None or chapter_document is None or (scene is not None and scene_document is None)
    if token is None:
        status, reason = "unknown", "OUTLINE_BINDING_UNAVAILABLE"
    elif not target_exists:
        status, reason = "missing", "OUTLINE_TARGET_NOT_FOUND"
    elif missing_stack:
        status, reason = "incomplete", "OUTLINE_STACK_INCOMPLETE"
    else:
        status, reason = "available", None
    action = ActionCapability(
        command="start_chapter",
        enabled=status == "available" and active_task_id is None and not active_task_blocked,
        label="生成本场景正文" if scene is not None else "生成本章正文",
        description="根据当前 Formal Outline 启动 Runtime 正文生成。",
        danger="none",
        required_fields=("expected_outline_snapshot_token",),
        reason_code="ACTIVE_TASK_EXISTS" if active_task_id or active_task_blocked else reason,
    ).as_dict()
    return {
        "outline": {
            "status": status,
            "outline_snapshot_token": token,
            "documents": identities,
            "reason_code": reason,
            "target": {"volume": volume, "chapter": chapter, "scene": scene},
        },
        "available_actions": (action,),
    }


def _read_mapping(path: Path) -> dict[str, Any]:
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    return dict(value) if isinstance(value, Mapping) else {}


def _canonical_history_document(story_root_path: Path, volume: int, chapter: int, scene: int | None = None) -> dict[str, Any]:
    """Return the latest committed canon document for a chapter/scene, or {}.

    Current Writeback emits direct YAML files, while the legacy/production
    history layout stores YAML below ``volume-XX/chapter-XXX/`` (and often
    ``scene-YYY.yaml``).  Read both layouts without leaving the scoped story
    root; Writeback remains the sole writer.
    """

    volume_dir = story_root_path / "history" / f"volume-{volume:02d}"
    if not volume_dir.is_dir():
        return {}
    chapter_name = f"chapter-{chapter:03d}"
    name = chapter_name if scene is None else f"{chapter_name}-scene-{int(scene):03d}"
    documents = [
        path for path in volume_dir.glob(f"{name}.*")
        if path.is_file() and path.suffix.lower() in {".yaml", ".yml"}
    ]
    chapter_dir = volume_dir / chapter_name
    if chapter_dir.is_dir():
        root = chapter_dir if scene is None else chapter_dir / f"scene-{int(scene):03d}"
        if root.is_dir():
            documents.extend(
                path for path in root.rglob("*")
                if path.is_file() and path.suffix.lower() in {".yaml", ".yml"}
            )
    if not documents:
        return {}
    return _read_mapping(sorted(set(documents), key=lambda path: path.as_posix())[-1])


class GuiQueryService:
    def __init__(
        self,
        library_root: Path,
        runtime_service: Any,
        *,
        summary_root: Path | None = None,
        developer_mode: bool = False,
        formal_outline_query: Callable[[str, str], Mapping[str, Any]] | None = None,
    ) -> None:
        self.library_root = library_root.resolve()
        self.runtime_service = runtime_service
        self.summary_root = (summary_root or (self.library_root / "runtime" / "gui-published-summaries")).resolve()
        self.developer_mode = developer_mode
        self.formal_outline_query = formal_outline_query
        self.scope = ScopeGuard(self.library_root)

    def _formal_outline(self, story_id: str, timeline_id: str) -> dict[str, Any]:
        if self.formal_outline_query is None:
            return {}
        value = self.formal_outline_query(story_id, timeline_id)
        return dict(value) if isinstance(value, Mapping) else {}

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
            initialization = project_initialization_status(self.library_root, str(row["story_id"]))
            row["initialization"] = initialization
            row["ready_to_open"] = True if initialization is None else bool(initialization["ready_to_open"])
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
        formal_index = _formal_outline_index(self._formal_outline(story_id, timeline_id))
        coordinates: set[tuple[int, int]] = set()
        scenes_by_coordinate: dict[tuple[int, int], set[int]] = {}
        coordinates.update(formal_index["chapters"])
        for volume, chapter, scene in formal_index["scenes"]:
            scenes_by_coordinate.setdefault((volume, chapter), set()).add(scene)
        history = root / "history"
        if history.is_dir():
            for volume_path in history.iterdir():
                if not volume_path.is_dir():
                    continue
                volume_match = _VOLUME_PART.match(volume_path.name)
                if not volume_match:
                    continue
                volume_num = int(volume_match.group(1))
                for chapter_path in volume_path.iterdir():
                    if chapter_path.is_dir():
                        chapter_match = _CHAPTER_PART.match(chapter_path.name)
                        if not chapter_match:
                            continue
                        chapter_num = int(chapter_match.group(1))
                        coordinates.add((volume_num, chapter_num))
                        for scene_path in chapter_path.iterdir():
                            candidate = scene_path.stem if scene_path.is_file() else scene_path.name
                            scene_match = _SCENE_PART.match(candidate)
                            if scene_match:
                                scenes_by_coordinate.setdefault((volume_num, chapter_num), set()).add(
                                    int(scene_match.group(1))
                                )
                        continue
                    if not chapter_path.is_file() or chapter_path.suffix.lower() not in {".yaml", ".yml"}:
                        continue
                    chapter_match = re.match(r"^chapter-(\d+)(?:-scene-(\d+))?$", chapter_path.stem)
                    if chapter_match:
                        chapter_num = int(chapter_match.group(1))
                        coordinates.add((volume_num, chapter_num))
                        if chapter_match.group(2) is not None:
                            scenes_by_coordinate.setdefault((volume_num, chapter_num), set()).add(int(chapter_match.group(2)))
        for row in self.runtime_service.list(story_id=story_id).get("runtime_tasks", []):
            coordinate = row.get("coordinate", {})
            if coordinate.get("timeline_id") == timeline_id and isinstance(coordinate.get("volume"), int) and isinstance(coordinate.get("chapter"), int):
                key = (coordinate["volume"], coordinate["chapter"])
                coordinates.add(key)
                if isinstance(coordinate.get("scene"), int):
                    scenes_by_coordinate.setdefault(key, set()).add(coordinate["scene"])
        chapters: list[dict[str, Any]] = []
        for volume, chapter in sorted(coordinates):
            canonical = bool(_canonical_history_document(root, volume, chapter))
            active_task_blocked = False
            try:
                active = self.runtime_service.active_task(story_id=story_id, timeline_id=timeline_id, volume=volume, chapter=chapter)["active_task"]
                active_id = active.get("task_id")
                state = self.runtime_service.snapshot(active_id, story_id=story_id)["runtime_snapshot"].get("state") if active_id else None
            except RuntimeOrchestratorError as exc:
                if exc.code != "ACTIVE_TASK_AMBIGUOUS":
                    raise
                active_id, state = None, "UNKNOWN"
                active_task_blocked = True
            current_working = working_status(state) if state else ("idle" if canonical else "outline_only")
            projection = _outline_target_projection(
                formal_index,
                volume=volume,
                chapter=chapter,
                scene=None,
                active_task_id=active_id,
                active_task_blocked=active_task_blocked,
            )
            chapters.append({
                "volume": volume,
                "chapter": chapter,
                "canonical_status": "committed" if canonical else "none",
                "working_status": current_working,
                "display_status": display_status("committed" if canonical else "none", current_working),
                "active_task_id": active_id,
                "scenes": tuple(sorted(scenes_by_coordinate.get((volume, chapter), set()))),
                "outline": projection["outline"],
                "available_actions": projection["available_actions"],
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
            active_draft=dict(snapshot["active_draft"]) if isinstance(snapshot.get("active_draft"), Mapping) else None,
            runtime_capabilities=project_capabilities(list(snapshot.get("capabilities", []))),
            runtime_progress=runtime_progress(snapshot.get("state"), task.get("last_error")),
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
        scene: int | None = None,
        selected_task_id: str | None = None,
    ) -> dict[str, Any]:
        story = self.scope.story(story_id)
        timeline = self.scope.timeline(story_id, timeline_id)
        formal_index = _formal_outline_index(self._formal_outline(story_id, timeline_id))
        active = self.runtime_service.active_task(
            story_id=story_id,
            timeline_id=timeline_id,
            volume=volume,
            chapter=chapter,
            scene=scene,
        )["active_task"]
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
            if scene is not None and identity.get("scene") != scene:
                raise GuiMiddlewareError("TASK_SCOPE_MISMATCH", "所选任务不属于当前场景。")
            snapshot = self.get_task_snapshot(story_id, timeline_id, selected_id)
        canonical_document = _canonical_history_document(story_root(self.library_root, story_id), volume, chapter, scene=scene)
        canonical = bool(canonical_document)
        canonical_meta = canonical_document.get("metadata", {}) if isinstance(canonical_document, Mapping) else {}
        canonical_view = {
            "content_ref": f"history:{story_id}:{canonical_meta.get('document_id') or ''}",
            "content_sha256": canonical_meta.get("canonical_content_sha256") or canonical_meta.get("document_sha256"),
            "document_id": canonical_meta.get("document_id"),
            "title": canonical_meta.get("title"),
            "version": str(canonical_meta.get("version") or ""),
            "status": canonical_meta.get("status"),
        } if canonical else {}
        current_working = working_status(snapshot.get("runtime_state")) if snapshot else ("idle" if canonical else "outline_only")
        artifacts = snapshot.get("artifacts", {}) if snapshot else {}
        active_draft = snapshot.get("active_draft") if snapshot else None
        draft_record = None
        if selected_id and isinstance(active_draft, Mapping):
            draft_record = {**dict(active_draft), "status": "validated"}
        draft = content_reference(selected_id, draft_record) if selected_id and draft_record else {}
        if draft and isinstance(active_draft, Mapping):
            draft.update({"producer": active_draft.get("producer"), "base_artifact_id": active_draft.get("base_artifact_id")})
        projection = _outline_target_projection(
            formal_index,
            volume=volume,
            chapter=chapter,
            scene=scene,
            active_task_id=active_id,
        )
        runtime_actions = list(snapshot.get("runtime_capabilities", ())) if selected_id == active_id and snapshot else []
        available_actions = tuple([*projection["available_actions"], *runtime_actions])
        return ChapterWorkspaceView(
            story=story,
            timeline=timeline,
            chapter={"volume": volume, "chapter": chapter, "scene": scene},
            canonical_status="committed" if canonical else "none",
            working_status=current_working,
            display_status=display_status("committed" if canonical else "none", current_working),
            active_task_id=active_id,
            selected_task_id=selected_id,
            task_history=task_history,
            outline=projection["outline"],
            canonical=canonical_view,
            draft=draft,
            review={"available": "audit_report" in artifacts or "reaudit_report" in artifacts},
            revision={"available": "revision_plan" in artifacts},
            approval={"available": "approval" in artifacts, "awaiting": snapshot.get("runtime_state") == "AWAITING_USER_APPROVAL" if snapshot else False},
            available_actions=available_actions,
            snapshot_token=snapshot.get("snapshot_token") if snapshot else None,
            production_effect=snapshot.get("production_effect", production_effect(None)) if snapshot else production_effect(None),
            developer_available=self.developer_mode,
        ).as_dict()

    def get_review_view(self, story_id: str, timeline_id: str, task_id: str) -> dict[str, Any]:
        task = self.scope.task(story_id, timeline_id, task_id)
        active = task.get("active_draft") if isinstance(task.get("active_draft"), Mapping) else {}
        artifact_types = {
            str(row.get("artifact_type"))
            for row in task.get("artifacts", [])
            if isinstance(row, Mapping)
        }
        report_type = "reaudit_report" if active.get("producer") == "reviser" and "reaudit_report" in artifact_types else "audit_report"
        record, value = self._artifact_value(story_id, timeline_id, task_id, report_type)
        report = value if isinstance(value, Mapping) else {}
        if report_type == "reaudit_report":
            metadata = report.get("metadata") if isinstance(report.get("metadata"), Mapping) else {}
            release = report.get("release_decision") if isinstance(report.get("release_decision"), Mapping) else {}
            resolutions = report.get("original_issue_resolutions") if isinstance(report.get("original_issue_resolutions"), list) else []
            new_issues = report.get("new_issues") if isinstance(report.get("new_issues"), list) else []
            issues = [
                {
                    "issue_id": row.get("issue_id"),
                    "title": "原审阅问题尚未解决",
                    "description": row.get("evidence") or "Re-Audit 未确认该问题已经解决。",
                    "severity": "需要继续处理",
                }
                for row in resolutions
                if isinstance(row, Mapping) and row.get("resolution") != "resolved"
            ] + [dict(row) for row in new_issues if isinstance(row, Mapping)]
            result = metadata.get("result")
            release_allowed = release.get("release_allowed") is True
        else:
            metadata = report.get("metadata") if isinstance(report.get("metadata"), Mapping) else {}
            completion = report.get("completion") if isinstance(report.get("completion"), Mapping) else {}
            issues = report.get("issues", []) if isinstance(report.get("issues"), list) else []
            result = report.get("result") or metadata.get("result") or report.get("status")
            release_allowed = completion.get("release_allowed") is True
        summary = {
            "kind": "re_audit" if report_type == "reaudit_report" else "full_audit",
            "status": record.get("status"),
            "sha256": record.get("sha256"),
            "result": result,
            "release_allowed": release_allowed,
            "issue_count": len(issues),
            "issues": tuple(dict(row) for row in issues if isinstance(row, Mapping)),
        }
        return ReviewView(task_id=task_id, audit=summary, content_ref=content_reference(task_id, record)["content_ref"]).as_dict()

    def get_revision_view(self, story_id: str, timeline_id: str, task_id: str) -> dict[str, Any]:
        task = self.scope.task(story_id, timeline_id, task_id)
        by_type = {row.get("artifact_type"): row for row in task.get("artifacts", []) if isinstance(row, Mapping)}
        plan = by_type.get("revision_plan", {})
        draft = task.get("active_draft") if isinstance(task.get("active_draft"), Mapping) else {}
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
        active = task.get("active_draft") if isinstance(task.get("active_draft"), Mapping) else {}
        approval = by_type.get("approval", {})
        approval_id = None
        if approval:
            _, value = self._artifact_value(story_id, timeline_id, task_id, "approval")
            approval_id = value.get("approval_id") if isinstance(value, Mapping) else None
        return ApprovalView(
            task_id=task_id,
            revised_draft_sha256=active.get("sha256"),
            draft_artifact_id=active.get("artifact_id"),
            draft_sha256=active.get("sha256"),
            producer=active.get("producer"),
            approval_id=approval_id,
            ready=task.get("lifecycle", {}).get("status") == "AWAITING_USER_APPROVAL",
        ).as_dict()

    def get_author_edit_view(self, story_id: str, timeline_id: str, task_id: str) -> dict[str, Any]:
        task = self.scope.task(story_id, timeline_id, task_id)
        diff = next((row for row in reversed(task.get("artifacts", [])) if isinstance(row, Mapping) and row.get("artifact_type") == "author-edit-diff"), None)
        return {
            "schema_version": "author-edit-view-v1.0",
            "task_id": task_id,
            "active_draft": dict(task["active_draft"]) if isinstance(task.get("active_draft"), Mapping) else None,
            "editable": any(row.get("command") == "submit_author_edit" and row.get("available") for row in self.runtime_service.snapshot(task_id, story_id=story_id)["runtime_snapshot"].get("capabilities", [])),
            "latest_diff": content_reference(task_id, diff) if isinstance(diff, Mapping) else None,
        }

    def get_writeback_view(self, story_id: str, timeline_id: str, task_id: str) -> dict[str, Any]:
        snapshot = self.get_task_snapshot(story_id, timeline_id, task_id)
        artifacts = snapshot.get("artifacts", {})
        return WritebackView(
            task_id=task_id,
            preview=content_reference(task_id, artifacts["writeback_preview"]) if "writeback_preview" in artifacts else None,
            state_delta=content_reference(task_id, artifacts["state_delta_proposal"]) if "state_delta_proposal" in artifacts else None,
            production_effect=snapshot["production_effect"],
        ).as_dict()

    def get_canonical_content(self, story_id: str, timeline_id: str, volume: int, chapter: int) -> dict[str, Any]:
        self.scope.timeline(story_id, timeline_id)
        document = _canonical_history_document(story_root(self.library_root, story_id), volume, chapter)
        if not document:
            raise GuiMiddlewareError("CANONICAL_CONTENT_MISSING", "该章节还没有正式入库的正稿。")
        meta = document.get("metadata", {}) if isinstance(document, Mapping) else {}
        content = document.get("content") if isinstance(document, Mapping) else None
        return {
            "schema_version": "gui-canonical-content-v1.0",
            "story_id": story_id,
            "timeline_id": timeline_id,
            "volume": volume,
            "chapter": chapter,
            "document_id": meta.get("document_id"),
            "title": meta.get("title"),
            "version": str(meta.get("version") or ""),
            "sha256": meta.get("canonical_content_sha256") or meta.get("document_sha256"),
            "content": content if isinstance(content, str) else "",
        }

    def get_content(self, story_id: str, timeline_id: str, task_id: str, artifact_id: str) -> dict[str, Any]:
        allowed = {"rendered_draft", "revised_draft", "author_edited_draft", "skeleton_draft"}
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
