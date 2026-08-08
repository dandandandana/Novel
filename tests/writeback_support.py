from __future__ import annotations

import copy
import hashlib
import shutil
from pathlib import Path
from typing import Any, Mapping

import yaml

from novel_rag.index import rebuild_isolated_indexes
from novel_rag.runtime import RuntimeOrchestrator
from novel_rag.runtime_pipeline import ExistingPipelineRuntimeDriver
from novel_rag.scaffold import create_story
from novel_rag.service import load_valid_documents
from novel_rag.documents import registered_story_ids
from novel_rag.writeback_runtime import CanonicalWritebackManager
from tests.revision_support import (
    DeterministicRevisionExecutor,
    LocalRevisionPlanningDriver,
)


STORY_ID = "writeback-fixture"
TASK_ID = "writeback-foundation-001"


def _dump(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(dict(value), allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")


def _metadata(document_id: str, document_type: str, title: str) -> dict[str, Any]:
    return {
        "document_id": document_id,
        "story_id": STORY_ID,
        "timeline_id": "main",
        "document_type": document_type,
        "title": title,
        "version": "1.0",
        "status": "active" if document_type != "history" else "canon",
    }


def prepare_production_library(tmp_path: Path, *, with_state: bool = False) -> tuple[Path, Path, dict[str, Path]]:
    source = Path(__file__).resolve().parents[1] / "novel-rag"
    library = tmp_path / "novel-rag"
    shutil.copytree(source / "shared", library / "shared")
    (library / "registry").mkdir(parents=True)
    shutil.copy2(source / "registry" / "layout.yaml", library / "registry" / "layout.yaml")
    _dump(library / "registry" / "stories.yaml", {"stories": []})
    create_story(library, story_id=STORY_ID, title="Writeback Fixture", timeline_id="main")
    paths: dict[str, Path] = {}
    if with_state:
        character = {
            "metadata": {
                **_metadata("state-current-hero-v1.0", "character_state", "Hero current state"),
                "character_id": "hero",
                "variant_id": "hero-main",
                "snapshot_type": "current",
                "effective_at": "before chapter",
            },
            "character_state": {"current_position": {"location": "door"}, "mental": {"dominant_emotions": ["wary"]}},
        }
        world = {
            "metadata": {**_metadata("world-state-current-v1.0", "world_state", "World current state"), "effective_at": "before chapter"},
            "world_state": {"timeline_position": "before greeting", "global_events": []},
        }
        outline = {
            "schema_ref": "hierarchical-outline-mvp-v1",
            "metadata": {
                **_metadata("outline-chapter-001-v1.0", "outline", "Chapter 1"),
                "outline_level": "chapter",
                "outline_id": "chapter-001",
                "document_key": "writeback-fixture:main:chapter:1:1",
                "source_hash": hashlib.sha256(b"fixture-outline").hexdigest(),
                "volume": 1,
                "chapter": 1,
                "scene": None,
            },
            "outline": {
                "summary": "A greeting occurs.",
                "goals": [], "must_happen": [], "must_preserve": [], "should_happen": [], "may_happen": [],
                "must_not_happen": [], "required_events": [], "required_order": [], "required_dialogue": [],
                "required_images": [], "required_reveals": [], "forbidden_reveals": [], "character_changes": [],
                "relationship_changes": [], "future_hooks": [], "nodes": [], "overrides": [],
            },
        }
        paths = {
            "character": library / "stories" / STORY_ID / "character-state" / "current" / "hero.yaml",
            "world": library / "stories" / STORY_ID / "world-state" / "current" / "world.yaml",
            "outline": library / "stories" / STORY_ID / "outline" / "chapters" / "volume-01" / "chapter-001.yaml",
        }
        _dump(paths["character"], character)
        _dump(paths["world"], world)
        _dump(paths["outline"], outline)
    index = library / "index"
    documents, issues = load_valid_documents(library)
    assert not issues, [(str(issue.path), issue.message) for issue in issues]
    rebuild_isolated_indexes(index, documents, registered_story_ids(library))
    return library, index, paths


def awaiting_approval_task(tmp_path: Path, *, with_state: bool = False) -> tuple[Path, Path, RuntimeOrchestrator, dict[str, Path]]:
    library, index, paths = prepare_production_library(tmp_path, with_state=with_state)
    request = {
        "request_id": TASK_ID,
        "task_id": TASK_ID,
        "story_id": STORY_ID,
        "timeline_id": "main",
        "volume": 1,
        "chapter": 1,
        "scene": None,
        "task_type": "chapter_generation",
    }
    initial = RuntimeOrchestrator(library, LocalRevisionPlanningDriver(), index_root=index)
    initial.start(request)
    executor = DeterministicRevisionExecutor()
    writeback_manager = CanonicalWritebackManager(library, index)
    runtime = RuntimeOrchestrator(
        library,
        ExistingPipelineRuntimeDriver(library, index, executor),
        index_root=index,
        writeback_recoverer=lambda task_id, story_id: writeback_manager.recover(task_id, story_id=story_id),
    )
    runtime.authorize_revision(TASK_ID, story_id=STORY_ID, authorized_action_ids=["revision-001"])
    return library, index, runtime, paths


def latest_artifact(task: Mapping[str, Any], artifact_type: str) -> Mapping[str, Any]:
    return next(row for row in reversed(task["artifacts"]) if row["artifact_type"] == artifact_type)


def approved_draft_hash(runtime: RuntimeOrchestrator) -> str:
    task = runtime.store.load(TASK_ID, story_id=STORY_ID)["runtime_task"]
    return str(latest_artifact(task, "revised_draft")["sha256"])


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def full_state_delta_proposal(runtime: RuntimeOrchestrator, paths: Mapping[str, Path]) -> dict[str, Any]:
    task = runtime.store.load(TASK_ID, story_id=STORY_ID)["runtime_task"]
    draft_record = latest_artifact(task, "revised_draft")
    draft_path = runtime.store.task_root(STORY_ID, TASK_ID) / str(draft_record["path"])
    draft = draft_path.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n").rstrip("\n") + "\n"
    start = draft.index("你好")
    end = start + len("你好")
    evidence_hash = hashlib.sha256(draft[start:end].encode("utf-8")).hexdigest()
    character_before = yaml.safe_load(paths["character"].read_text(encoding="utf-8"))
    character_after = copy.deepcopy(character_before)
    character_after["character_state"]["mental"]["dominant_emotions"] = ["reassured"]
    world_before = yaml.safe_load(paths["world"].read_text(encoding="utf-8"))
    world_after = copy.deepcopy(world_before)
    world_after["world_state"]["timeline_position"] = "after greeting"
    outline_before = yaml.safe_load(paths["outline"].read_text(encoding="utf-8"))
    outline_after = copy.deepcopy(outline_before)
    outline_after["metadata"]["execution_status"] = "committed"
    outline_after["metadata"]["canonical_prose_sha256"] = "bound-during-fixture"
    history_event = {
        "metadata": {
            **_metadata("history-event-greeting", "history", "Greeting event"),
            "volume": 1,
            "chapter": 1,
            "scene": None,
            "event_id": "greeting-event",
            "source_draft_sha256": draft_record["sha256"],
            "source_span": {"start": start, "end": end},
        },
        "event_summary": "The characters exchange a greeting.",
        "content": "你好\n",
    }
    common = {
        "evidence_span": {"start": start, "end": end},
        "evidence_text_hash": evidence_hash,
        "confidence": 1.0,
        "required": True,
        "requires_review": False,
    }
    return {
        "schema_version": "state-delta-proposal-v1.0",
        "task_id": TASK_ID,
        "story_id": STORY_ID,
        "timeline_id": "main",
        "source_draft_sha256": draft_record["sha256"],
        "extraction": {"executor": "isolated-high-semantic-fixture", "model_calls": 1},
        "history_events": [{
            **common,
            "delta_id": "history-greeting",
            "type": "history_event",
            "target": "history/events/greeting-event.yaml",
            "before": None,
            "after": history_event,
            "expected_before_hash": None,
            "operation": "add",
        }],
        "character_state_changes": [{
            **common,
            "delta_id": "character-hero",
            "type": "character_state",
            "target": "character-state/current/hero.yaml",
            "before": character_before,
            "after": character_after,
            "expected_before_hash": _hash(paths["character"]),
            "operation": "update",
        }],
        "world_state_changes": [{
            **common,
            "delta_id": "world-timeline",
            "type": "world_state",
            "target": "world-state/current/world.yaml",
            "before": world_before,
            "after": world_after,
            "expected_before_hash": _hash(paths["world"]),
            "operation": "update",
        }],
        "outline_progress": [{
            **common,
            "delta_id": "outline-progress",
            "type": "outline_progress",
            "target": "outline/chapters/volume-01/chapter-001.yaml",
            "before": outline_before,
            "after": outline_after,
            "expected_before_hash": _hash(paths["outline"]),
            "operation": "update",
        }],
    }
