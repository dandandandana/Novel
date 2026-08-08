from __future__ import annotations

import hashlib
import threading
from pathlib import Path

import pytest
import yaml

from novel_rag.gui_middleware.queries import GuiQueryService
from novel_rag.project_lifecycle import ProjectLifecycleError, ProjectLifecycleService


def _library(tmp_path: Path) -> Path:
    root = tmp_path / "library"
    (root / "registry").mkdir(parents=True)
    (root / "registry" / "stories.yaml").write_text("stories: []\n", encoding="utf-8")
    (root / "shared" / "registry").mkdir(parents=True)
    (root / "shared" / "registry" / "module-defaults.yaml").write_text("modules: []\n", encoding="utf-8")
    return root


def _request(command_id: str = "create-1", story_id: str = "new-story") -> dict:
    return {
        "command_id": command_id,
        "project": {
            "title": "New Story",
            "story_id": story_id,
            "description": "A project",
            "initial_timeline_id": "main",
            "initial_timeline_name": "Main",
            "language": "zh-CN",
            "inherit_shared": True,
        },
    }


def test_create_project_reaches_ready_and_is_idempotent(tmp_path):
    root = _library(tmp_path)
    service = ProjectLifecycleService(root)

    first = service.create(_request())
    second = service.create(_request())

    assert first == second
    assert first["state"] == "READY"
    assert first["title"] == "New Story"
    assert first["capabilities"] == {"retry_project_initialization": False}
    assert all(first["verification"].values())
    assert (root / "stories" / "new-story" / "registry" / "timelines.yaml").is_file()
    assert (root / "index" / "stories" / "new-story.db").is_file()


def test_same_command_with_different_request_is_rejected(tmp_path):
    service = ProjectLifecycleService(_library(tmp_path))
    service.create(_request())
    changed = _request()
    changed["project"]["title"] = "Different"
    with pytest.raises(ProjectLifecycleError) as caught:
        service.create(changed)
    assert caught.value.code == "COMMAND_ID_REUSE_CONFLICT"


def test_new_command_for_existing_story_is_rejected(tmp_path):
    service = ProjectLifecycleService(_library(tmp_path))
    service.create(_request())
    with pytest.raises(ProjectLifecycleError) as caught:
        service.create(_request("create-2"))
    assert caught.value.code == "PROJECT_ALREADY_EXISTS"


@pytest.mark.parametrize("point", [
    "after_story_layout_created",
    "after_timeline_initialized",
    "during_registry_update",
    "after_story_registered",
    "during_index_initialization",
    "after_index_initialized",
    "during_verification",
    "after_verification",
])
def test_failure_receipt_is_durable_and_retry_reconciles(point, tmp_path):
    root = _library(tmp_path)
    armed = {"value": True}

    def fail(selected: str) -> None:
        if selected == point and armed["value"]:
            armed["value"] = False
            raise RuntimeError(f"injected:{point}")

    service = ProjectLifecycleService(root, fault_injector=fail)
    with pytest.raises(ProjectLifecycleError) as caught:
        service.create(_request())
    assert caught.value.initialization_id
    failed = service.get(caught.value.initialization_id)
    assert failed["state"] == "INITIALIZATION_FAILED"
    assert failed["failure"]["recoverable"] is True
    assert failed["capabilities"] == {"retry_project_initialization": True}
    if "registry" in point or "registered" in point:
        assert failed["failure"]["code"] == "PROJECT_REGISTRY_FAILURE"
    elif "index" in point:
        assert failed["failure"]["code"] == "PROJECT_INDEX_INITIALIZATION_FAILURE"
    elif "verification" in point:
        assert failed["failure"]["code"] == "PROJECT_VERIFICATION_FAILED"

    ready = service.retry(caught.value.initialization_id)
    assert ready["state"] == "READY"
    catalog = yaml.safe_load((root / "registry" / "stories.yaml").read_text(encoding="utf-8"))
    assert [row["story_id"] for row in catalog["stories"]] == ["new-story"]


@pytest.mark.parametrize("story_id", ["", "../evil", "Upper", "con", "shared", "a" * 65])
def test_invalid_story_ids_are_rejected(story_id, tmp_path):
    with pytest.raises(ProjectLifecycleError) as caught:
        ProjectLifecycleService(_library(tmp_path)).create(_request(story_id=story_id))
    assert caught.value.code == "PROJECT_ID_INVALID"


@pytest.mark.parametrize("timeline_id", ["../main", "Main", "global", "__shared__", "a" * 65])
def test_invalid_or_reserved_timeline_ids_are_rejected(timeline_id, tmp_path):
    request = _request()
    request["project"]["initial_timeline_id"] = timeline_id
    with pytest.raises(ProjectLifecycleError) as caught:
        ProjectLifecycleService(_library(tmp_path)).create(request)
    assert caught.value.code == "PROJECT_ID_INVALID"


def test_project_creation_does_not_modify_existing_or_shared_indexes(tmp_path):
    root = _library(tmp_path)
    shared = root / "index" / "shared.db"
    existing = root / "index" / "stories" / "existing.db"
    existing.parent.mkdir(parents=True)
    shared.write_bytes(b"shared-evidence")
    existing.write_bytes(b"story-evidence")
    before = [hashlib.sha256(path.read_bytes()).hexdigest() for path in (shared, existing)]

    ProjectLifecycleService(root).create(_request())

    after = [hashlib.sha256(path.read_bytes()).hexdigest() for path in (shared, existing)]
    assert after == before


def test_retry_rebuilds_invalid_receipt_owned_story_index(tmp_path):
    root = _library(tmp_path)
    armed = {"value": True}
    def fail(point: str) -> None:
        if point == "after_index_initialized" and armed["value"]:
            armed["value"] = False
            raise RuntimeError("stop after index")
    service = ProjectLifecycleService(root, fault_injector=fail)
    with pytest.raises(ProjectLifecycleError) as caught:
        service.create(_request())
    (root / "index" / "stories" / "new-story.db").write_bytes(b"corrupt")

    ready = service.retry(caught.value.initialization_id)

    assert ready["state"] == "READY"
    assert ready["verification"]["story_index_valid"] is True


def test_bookshelf_marks_registered_but_failed_project_not_openable(tmp_path):
    root = _library(tmp_path)

    def fail(point: str) -> None:
        if point == "after_story_registered":
            raise RuntimeError("stop")

    service = ProjectLifecycleService(root, fault_injector=fail)
    with pytest.raises(ProjectLifecycleError):
        service.create(_request())

    class Runtime:
        def list(self, **_kwargs):
            return {"runtime_tasks": []}

    view = GuiQueryService(root, Runtime()).list_books()
    assert view["books"][0]["ready_to_open"] is False
    assert view["books"][0]["initialization"]["state"] == "INITIALIZATION_FAILED"


def test_bookshelf_marks_ready_project_openable_and_status_query_is_read_only(tmp_path):
    root = _library(tmp_path)
    service = ProjectLifecycleService(root)
    created = service.create(_request())
    receipt_path = service.store.path(created["initialization_id"])
    before = receipt_path.stat().st_mtime_ns

    queried = service.get(created["initialization_id"])
    class Runtime:
        def list(self, **_kwargs):
            return {"runtime_tasks": []}
    book = GuiQueryService(root, Runtime()).list_books()["books"][0]

    assert queried == created
    assert receipt_path.stat().st_mtime_ns == before
    assert book["ready_to_open"] is True
    assert book["initialization"]["state"] == "READY"


def test_concurrent_commands_for_same_story_have_single_owner(tmp_path):
    root = _library(tmp_path)
    barrier = threading.Barrier(2)
    services = [ProjectLifecycleService(root), ProjectLifecycleService(root)]
    originals = [service._run for service in services]
    for service, original in zip(services, originals):
        def synchronized(receipt, *, original=original):
            barrier.wait(timeout=3)
            return original(receipt)
        service._run = synchronized  # type: ignore[method-assign]

    results: list[object] = []
    def invoke(service, command_id):
        try:
            results.append(service.create(_request(command_id)))
        except ProjectLifecycleError as exc:
            results.append(exc)

    threads = [
        threading.Thread(target=invoke, args=(services[0], "concurrent-1")),
        threading.Thread(target=invoke, args=(services[1], "concurrent-2")),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)

    assert sum(isinstance(value, dict) and value["state"] == "READY" for value in results) == 1
    errors = [value for value in results if isinstance(value, ProjectLifecycleError)]
    assert len(errors) == 1
    assert errors[0].code in {"PROJECT_ALREADY_EXISTS", "PROJECT_INITIALIZATION_CONFLICT"}


def test_story_lock_conflicts_only_while_owner_is_alive(tmp_path):
    service = ProjectLifecycleService(_library(tmp_path))
    with service.store.story_lock("new-story"):
        with pytest.raises(ProjectLifecycleError) as caught:
            with service.store.story_lock("new-story"):
                pass
        assert caught.value.code == "PROJECT_INITIALIZATION_CONFLICT"

    with service.store.story_lock("new-story"):
        pass


def test_normal_failure_contract_does_not_expose_physical_paths(tmp_path):
    root = _library(tmp_path)
    def fail(point: str) -> None:
        if point == "during_index_initialization":
            raise OSError(r"cannot open D:\secret\story.db")
    service = ProjectLifecycleService(root, fault_injector=fail)

    with pytest.raises(ProjectLifecycleError) as caught:
        service.create(_request())
    public = service.get(caught.value.initialization_id)

    assert "D:\\" not in str(caught.value)
    assert "D:\\" not in str(public["failure"])
    internal = service.store.load(caught.value.initialization_id)
    assert r"D:\secret\story.db" in internal["failure"]["developer_detail"]
