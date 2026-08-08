from __future__ import annotations

from pathlib import Path

import pytest
import yaml

import novel_rag.outline as outline_module
import novel_rag.outline_middleware.planning as outline_planning_module
from novel_rag.gui_middleware import GuiApplicationService
from novel_rag.outline import import_outline_documents, normalize_sources
from novel_rag.runtime import new_runtime_task
from novel_rag.runtime_service import RuntimeService
from novel_rag.scaffold import create_story


FIXTURE = Path(__file__).parent / "fixtures" / "outline" / "multi-level.md"


@pytest.fixture(autouse=True)
def _allow_isolated_workspace(monkeypatch, tmp_path):
    original = outline_module.ensure_within_workspace
    monkeypatch.setattr(
        outline_module,
        "ensure_within_workspace",
        lambda path, *, workspace_root=tmp_path.resolve(): original(path, workspace_root=workspace_root),
    )
    monkeypatch.setattr(outline_module, "WORKSPACE_ROOT", tmp_path.resolve())
    monkeypatch.setattr(outline_planning_module, "WORKSPACE_ROOT", tmp_path.resolve())


class _NoProposalCalls:
    def __init__(self) -> None:
        self.calls = 0

    def execute(self, *_args, **_kwargs):
        self.calls += 1
        raise AssertionError("proposal execution is outside this deterministic acceptance path")


class _PersistingRuntime:
    def __init__(self, library: Path) -> None:
        self.reader = RuntimeService(library, lambda _task_id, _story_id: None)
        self.store = self.reader.store
        self.start_calls = 0

    def start(self, request):
        self.start_calls += 1
        value = self.store.create(new_runtime_task(request))
        return {"runtime_result": {"task_id": value["runtime_task"]["task_id"], "status": "CREATED"}}

    def list(self, **kwargs):
        return self.reader.list(**kwargs)

    def active_task(self, **kwargs):
        return self.reader.active_task(**kwargs)

    def snapshot(self, *args, **kwargs):
        return self.reader.snapshot(*args, **kwargs)


def _library(tmp_path: Path) -> Path:
    library = tmp_path / "library"
    (library / "registry").mkdir(parents=True)
    (library / "registry/layout.yaml").write_text(yaml.safe_dump({"layout_version": "2.0"}), encoding="utf-8")
    (library / "registry/stories.yaml").write_text(yaml.safe_dump({"stories": []}), encoding="utf-8")
    (library / "shared/registry").mkdir(parents=True)
    (library / "shared/registry/module-defaults.yaml").write_text(yaml.safe_dump({"modules": []}), encoding="utf-8")
    (library / "shared/registry/version-map.yaml").write_text(yaml.safe_dump({"versions": []}), encoding="utf-8")
    create_story(library, story_id="story-a", title="Story A")
    source = tmp_path / "formal.md"
    source.write_bytes(FIXTURE.read_bytes())
    import_outline_documents(
        library,
        library / "index",
        normalize_sources([source], workspace_root=tmp_path, story_id="story-a", timeline_id="main"),
    )
    return library


def test_formal_outline_to_persisted_runtime_binding_vertical_path(tmp_path: Path) -> None:
    library = _library(tmp_path)
    runtime = _PersistingRuntime(library)
    outline_executor = _NoProposalCalls()
    knowledge_executor = _NoProposalCalls()
    app = GuiApplicationService(
        library,
        runtime,
        outline_proposal_executor=outline_executor,
        knowledge_proposal_executor=knowledge_executor,
    )

    directory = app.queries.list_chapters("story-a", "main")
    row = next(item for item in directory["chapters"] if (item["volume"], item["chapter"]) == (4, 18))
    assert row["working_status"] == "outline_only"
    assert row["scenes"] == (2,)
    workspace = app.queries.get_chapter_workspace("story-a", "main", 4, 18)
    assert workspace["outline"]["status"] == "available"
    assert workspace["available_actions"][0]["enabled"] is True

    request = {
        "command_id": "start-formal-4-18",
        "story_id": "story-a",
        "timeline_id": "main",
        "volume": 4,
        "chapter": 18,
        "task_id": "task-formal-4-18",
        "expected_outline_snapshot_token": workspace["outline"]["outline_snapshot_token"],
    }
    first = app.commands.start_chapter(**request)
    second = app.commands.start_chapter(**request)

    persisted = runtime.store.load("task-formal-4-18", story_id="story-a")["runtime_task"]["request"]
    binding = persisted["outline_binding"]
    assert first["deduplicated"] is False
    assert second["deduplicated"] is True
    assert runtime.start_calls == 1
    assert binding["target"] == {"volume": 4, "chapter": 18, "scene": None}
    assert [item["level"] for item in binding["documents"]] == ["series", "volume", "chapter"]
    assert all(item["document_sha256"] for item in binding["documents"])
    assert outline_executor.calls == knowledge_executor.calls == 0
