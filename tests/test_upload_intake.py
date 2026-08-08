from __future__ import annotations

import hashlib
import io
import os
import stat
import threading
from pathlib import Path

import pytest
import yaml

from novel_rag.documents import iter_story_documents
from novel_rag.index import rebuild_scope_index_atomically, search_isolated
from novel_rag.project_lifecycle import ProjectLifecycleError, ProjectLifecycleService
from novel_rag.scaffold import create_story
from novel_rag.upload_intake import UploadIntakeError, UploadIntakeService


def _write_yaml(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(value, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _library(tmp_path: Path) -> Path:
    root = tmp_path / "library"
    _write_yaml(root / "registry/layout.yaml", {"layout_version": "2.0"})
    _write_yaml(root / "registry/stories.yaml", {"stories": []})
    _write_yaml(root / "shared/registry/module-defaults.yaml", {"modules": []})
    _write_yaml(root / "shared/registry/version-map.yaml", {"versions": []})
    create_story(root, story_id="story-a", title="Story A")
    create_story(root, story_id="story-b", title="Story B")
    return root


def _scope(story_id: str = "story-a", timeline_id: str = "main") -> dict[str, str]:
    return {"kind": "story", "story_id": story_id, "timeline_id": timeline_id}


def _create(service: UploadIntakeService, *, command_id: str = "upload-1", filename: str = "notes.md",
            media_type: str = "text/markdown", content: bytes = b"UPLOAD_SENTINEL", intent: str = "knowledge_import",
            scope: dict[str, str] | None = None) -> dict:
    return service.create_upload(
        command_id=command_id,
        target_scope=scope or _scope(),
        upload_intent=intent,
        original_filename=filename,
        media_type=media_type,
        content=content,
    )


@pytest.mark.parametrize(("filename", "media_type", "content"), [
    ("notes.md", "text/markdown", "Markdown 哨兵".encode()),
    ("notes.txt", "text/plain", "TXT 哨兵".encode()),
    ("notes.yaml", "application/yaml", "key: YAML_哨兵\n".encode()),
])
def test_supported_text_upload_is_received_immutable_and_resolvable(filename, media_type, content, tmp_path):
    root = _library(tmp_path)
    service = UploadIntakeService(root)

    receipt = _create(service, filename=filename, media_type=media_type, content=content)
    resolved = service.resolve_upload(
        receipt["upload_id"], expected_scope=_scope(), expected_intent="knowledge_import",
        expected_sha256=hashlib.sha256(content).hexdigest(),
    )

    assert receipt["upload_id"].startswith("up-")
    assert receipt["upload_sha256"] == hashlib.sha256(content).hexdigest()
    assert receipt["size_bytes"] == len(content)
    assert receipt["target_scope"] == _scope()
    assert receipt["storage_state"] == "RECEIVED"
    assert resolved.content == content
    content_path = next((root / "stories/story-a/runtime/upload-intake/objects").rglob(f"content{Path(filename).suffix}"))
    assert content_path.stat().st_mode & stat.S_IWRITE == 0
    assert str(root) not in str(receipt)


def test_intake_accepts_utf8_yaml_bytes_without_owning_yaml_semantics(tmp_path):
    root = _library(tmp_path)
    receipt = _create(
        UploadIntakeService(root), filename="proposal.yaml", media_type="application/yaml", content=b"key: ["
    )
    assert receipt["storage_state"] == "RECEIVED"


@pytest.mark.parametrize("filename", [
    "../evil.md", r"..\evil.md", r"C:\evil.md", r"\\server\share\evil.md",
    "con.md", "bad\x00name.md", "trailing .md ",
])
def test_unsafe_filename_is_rejected_without_escape(filename, tmp_path):
    root = _library(tmp_path)
    with pytest.raises(UploadIntakeError) as caught:
        _create(UploadIntakeService(root), filename=filename)
    assert caught.value.code == "UPLOAD_FILENAME_INVALID"
    assert not list(root.parent.glob("evil.md"))


def test_unsupported_oversized_and_invalid_encoding_leave_no_received_object(tmp_path):
    root = _library(tmp_path)
    cases = [
        ({"filename": "data.bin", "media_type": "application/octet-stream", "content": b"x"}, "UPLOAD_TYPE_UNSUPPORTED"),
        ({"filename": "data.txt", "media_type": "text/plain", "content": b"12345"}, "UPLOAD_TOO_LARGE"),
        ({"filename": "data.txt", "media_type": "text/plain", "content": b"\xff"}, "UPLOAD_ENCODING_INVALID"),
    ]
    for index, (kwargs, code) in enumerate(cases):
        service = UploadIntakeService(root, max_upload_bytes=4)
        with pytest.raises(UploadIntakeError) as caught:
            _create(service, command_id=f"bad-{index}", **kwargs)
        assert caught.value.code == code
    assert not (root / "stories/story-a/runtime/upload-intake/objects").exists()


class _InterruptedStream:
    def __init__(self) -> None:
        self.calls = 0

    def read(self, _size: int) -> bytes:
        self.calls += 1
        if self.calls == 1:
            return b"partial"
        raise OSError(r"disconnect at D:\private\upload.tmp")


@pytest.mark.parametrize("fault_point", ["during_stream", "after_content_write", "before_receipt_write", "before_promotion"])
def test_partial_failure_has_no_complete_receipt_or_consumable_object(fault_point, tmp_path):
    root = _library(tmp_path)
    def fail(point: str) -> None:
        if point == fault_point:
            raise OSError(r"failure at D:\private\upload.tmp")
    service = UploadIntakeService(root, fault_injector=fail)
    with pytest.raises(UploadIntakeError) as caught:
        _create(service)
    assert caught.value.code == "UPLOAD_RECEIVE_FAILED"
    assert r"D:\private" not in str(caught.value)
    objects = root / "stories/story-a/runtime/upload-intake/objects"
    assert not objects.exists() or not list(objects.iterdir())
    journals = list((root / "runtime/upload-intake/commands").glob("*.yaml"))
    assert not any((yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("storage_state") == "RECEIVED" for path in journals)


def test_interrupted_stream_is_cleaned_without_command_receipt(tmp_path):
    root = _library(tmp_path)
    service = UploadIntakeService(root)
    with pytest.raises(UploadIntakeError) as caught:
        service.create_upload(
            command_id="disconnect", target_scope=_scope(), upload_intent="outline_import",
            original_filename="outline.txt", media_type="text/plain", content=_InterruptedStream(),
        )
    assert caught.value.code == "UPLOAD_RECEIVE_FAILED"
    assert not (root / "runtime/upload-intake/commands").exists()


def test_retry_after_durable_command_reservation_recovers_same_upload_identity(tmp_path):
    root = _library(tmp_path)
    armed = {"value": True}
    def fail(point: str) -> None:
        if point == "after_command_reservation" and armed["value"]:
            armed["value"] = False
            raise OSError("response lost after reservation")
    service = UploadIntakeService(root, fault_injector=fail)
    with pytest.raises(UploadIntakeError):
        _create(service)
    journal_path = next((root / "runtime/upload-intake/commands").glob("*.yaml"))
    reserved = yaml.safe_load(journal_path.read_text(encoding="utf-8"))

    receipt = _create(service)

    assert receipt["upload_id"] == reserved["upload_id"]
    assert len(list((root / "stories/story-a/runtime/upload-intake/objects").iterdir())) == 1


def test_command_idempotency_conflicts_and_distinct_content_identity(tmp_path):
    root = _library(tmp_path)
    service = UploadIntakeService(root)
    first = _create(service)
    assert _create(service) == first
    second_identity = _create(service, command_id="upload-2")
    assert second_identity["upload_id"] != first["upload_id"]
    for kwargs in (
        {"content": b"different"},
        {"scope": _scope("story-b")},
        {"intent": "outline_import"},
    ):
        with pytest.raises(UploadIntakeError) as caught:
            _create(service, **kwargs)
        assert caught.value.code == "COMMAND_ID_REUSE_CONFLICT"


def test_concurrent_identical_commands_reconcile_one_object(tmp_path):
    root = _library(tmp_path)
    services = [UploadIntakeService(root), UploadIntakeService(root)]
    barrier = threading.Barrier(2)
    results: list[dict] = []
    errors: list[Exception] = []
    def invoke(service: UploadIntakeService) -> None:
        try:
            barrier.wait(timeout=3)
            results.append(_create(service))
        except Exception as exc:
            errors.append(exc)
    threads = [threading.Thread(target=invoke, args=(service,)) for service in services]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=8)
    assert not errors
    assert len(results) == 2 and results[0] == results[1]
    assert len(list((root / "stories/story-a/runtime/upload-intake/objects").iterdir())) == 1


def test_scope_intent_and_integrity_are_enforced_on_resolution(tmp_path):
    root = _library(tmp_path)
    service = UploadIntakeService(root)
    receipt = _create(service)
    with pytest.raises(UploadIntakeError) as caught:
        service.resolve_upload(receipt["upload_id"], expected_scope=_scope("story-b"), expected_intent="knowledge_import")
    assert caught.value.code == "UPLOAD_SCOPE_MISMATCH"
    with pytest.raises(UploadIntakeError) as caught:
        service.resolve_upload(receipt["upload_id"], expected_scope=_scope(), expected_intent="outline_import")
    assert caught.value.code == "UPLOAD_INTENT_MISMATCH"
    content_path = next((root / "stories/story-a/runtime/upload-intake/objects").rglob("content.md"))
    content_path.chmod(stat.S_IWRITE | stat.S_IREAD)
    content_path.write_bytes(b"tampered")
    with pytest.raises(UploadIntakeError) as caught:
        service.resolve_upload(receipt["upload_id"], expected_scope=_scope(), expected_intent="knowledge_import")
    assert caught.value.code == "UPLOAD_INTEGRITY_FAILED"


def test_quarantine_is_excluded_from_formal_loaders_indexes_and_retrieval(tmp_path):
    root = _library(tmp_path)
    index_root = root / "index"
    rebuild_scope_index_atomically(index_root, [], story_id="story-a")
    rebuild_scope_index_atomically(index_root, [])
    story_index = index_root / "stories/story-a.db"
    shared_index = index_root / "shared.db"
    before = [hashlib.sha256(path.read_bytes()).hexdigest() for path in (story_index, shared_index)]

    _create(UploadIntakeService(root), content="INTAKE_ONLY_SENTINEL 独有资料".encode())

    after = [hashlib.sha256(path.read_bytes()).hexdigest() for path in (story_index, shared_index)]
    assert after == before
    assert not any("upload-intake" in path.parts for path in iter_story_documents(root, "story-a"))
    assert search_isolated(index_root, "INTAKE_ONLY_SENTINEL", "story-a", "main", include_shared=False) == []


def test_shared_scope_reuses_explicit_capability_boundary(tmp_path):
    root = _library(tmp_path)
    shared = {"kind": "shared", "story_id": "__shared__", "timeline_id": "global"}
    with pytest.raises(UploadIntakeError) as caught:
        _create(UploadIntakeService(root), scope=shared)
    assert caught.value.code == "UPLOAD_SCOPE_INVALID"
    receipt = _create(UploadIntakeService(root, allow_shared=True), scope=shared)
    assert receipt["target_scope"] == shared
    assert not (root / "index/shared.db").exists()


def test_registered_but_failed_project_scope_is_not_usable_for_upload(tmp_path):
    root = tmp_path / "library"
    _write_yaml(root / "registry/layout.yaml", {"layout_version": "2.0"})
    _write_yaml(root / "registry/stories.yaml", {"stories": []})
    _write_yaml(root / "shared/registry/module-defaults.yaml", {"modules": []})
    def fail(point: str) -> None:
        if point == "after_story_registered":
            raise RuntimeError("stop before project READY")
    with pytest.raises(ProjectLifecycleError):
        ProjectLifecycleService(root, fault_injector=fail).create({
            "command_id": "create-incomplete",
            "project": {"title": "Incomplete", "story_id": "incomplete", "initial_timeline_id": "main"},
        })

    with pytest.raises(UploadIntakeError) as caught:
        _create(UploadIntakeService(root), scope=_scope("incomplete"))
    assert caught.value.code == "UPLOAD_SCOPE_INVALID"
