from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import yaml

from novel_rag.index import SqliteIndex
from novel_rag.outline_middleware import OutlineApplicationService, OutlineMiddlewareError, OutlineScope
from novel_rag.scaffold import create_story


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


def _scope(story_id: str = "story-a") -> dict[str, str]:
    return {"kind": "story", "story_id": story_id, "timeline_id": "main"}


def _outline_content(label: str) -> dict:
    return {"summary": label, "nodes": [{"content": label, "order": 1}]}


def _proposal(*documents: dict) -> dict:
    return {"documents": list(documents)}


class _ProposalExecutor:
    def __init__(self, proposal: dict) -> None:
        self.proposal = proposal

    def execute(self, source, context):
        return {
            "schema_version": "outline-import-v0.1",
            "import_id": context.import_id,
            "source_upload_id": source.upload_id,
            "source_upload_sha256": source.upload_sha256,
            **self.proposal,
        }


def _document(
    proposal_id: str = "chapter-1",
    *,
    level: str = "chapter",
    volume: int | None = 1,
    chapter: int | None = 1,
    scene: int | None = None,
    label: str = "OUTLINE_SENTINEL",
    operation: str = "add",
    included: bool = True,
    version_intention: str | None = None,
) -> dict:
    coordinate = {key: value for key, value in {"volume": volume, "chapter": chapter, "scene": scene}.items() if value is not None}
    row = {
        "proposal_document_id": proposal_id,
        "title": label,
        "level": level,
        "content": _outline_content(label),
        "coordinate_intention": coordinate,
        "operation_intention": operation,
        "included": included,
    }
    if version_intention is not None:
        row["version_intention"] = version_intention
    return row


def _stage(tmp_path: Path, *, proposal: dict | None = None, command: str = "upload-1", filename: str = "outline.md"):
    root = _library(tmp_path)
    proposed = proposal or _proposal(_document())
    app = OutlineApplicationService(root, root / "index", proposal_executor=_ProposalExecutor(proposed))
    staged = app.commands.create_outline_upload(
        command_id=command,
        target_scope=_scope(),
        original_filename=filename,
        media_type={".yaml": "application/yaml", ".txt": "text/plain"}.get(Path(filename).suffix, "text/markdown"),
        content=b"raw source",
    )
    scope = OutlineScope("story", "story-a", "main")
    analyzed = app.commands.analyze_outline_import(
        staged["import_id"], command_id="analyze-1", scope=scope,
        expected_snapshot_token=staged["snapshot_token"],
    )
    return root, app, scope, analyzed


def _ready(tmp_path: Path, *, proposal: dict | None = None):
    root, app, scope, analyzed = _stage(tmp_path, proposal=proposal)
    ready = app.commands.validate_outline_proposal(analyzed["import_id"], command_id="validate-1", scope=scope)
    return root, app, scope, ready


def _approval(app: OutlineApplicationService, scope: OutlineScope, ready: dict) -> tuple[str, list[dict[str, str]]]:
    preview = app.queries.get_outline_import_preview(ready["import_id"], scope)
    documents = [{
        "proposal_document_id": row["proposal_document_id"],
        "normalized_document_sha256": row["normalized_document_sha256"],
    } for row in preview["documents"]]
    return preview["outline_import_plan_sha256"], documents


@pytest.mark.parametrize("filename", ["outline.yaml", "outline.md", "outline.txt"])
def test_upload_reuses_shared_intake_and_proposal_supports_all_source_formats(tmp_path, filename):
    root, app, scope, analyzed = _stage(tmp_path, filename=filename)
    assert analyzed["state"] == "PROPOSAL_READY"
    objects = list((root / "stories/story-a/runtime/upload-intake/objects").iterdir())
    assert len(objects) == 1
    interaction = root / "stories/story-a/runtime/outline-imports" / analyzed["import_id"]
    assert not list(interaction.glob("content.*"))
    proposal = app.queries.get_outline_import_proposal(analyzed["import_id"], scope)
    assert proposal["source_upload_sha256"] == analyzed["source_upload_sha256"]


def test_four_levels_split_exclude_and_user_edit_are_resolved_by_outline_core(tmp_path):
    proposal = _proposal(
        _document("series", level="series", volume=None, chapter=None, label="Series"),
        _document("volume", level="volume", volume=1, chapter=None, label="Volume"),
        _document("chapter", level="chapter", volume=1, chapter=2, label="Chapter"),
        _document("scene", level="scene", volume=1, chapter=2, scene=3, label="Scene"),
        _document("excluded", level="chapter", volume=9, chapter=9, included=False),
    )
    root, app, scope, analyzed = _stage(tmp_path, proposal=proposal)
    edited = app.queries.get_outline_import_proposal(analyzed["import_id"], scope)
    edited["documents"][2]["coordinate_intention"]["chapter"] = 4
    edited["documents"][2]["content"]["summary"] = "USER_EDITED"
    updated = app.commands.update_outline_proposal(
        analyzed["import_id"], edited, command_id="edit-1", scope=scope,
    )
    assert updated["plan_sha256"] is None
    ready = app.commands.validate_outline_proposal(updated["import_id"], command_id="validate-levels", scope=scope)
    assert ready["state"] == "READY_FOR_CONFIRMATION"
    preview = app.queries.get_outline_import_preview(ready["import_id"], scope)
    assert [row["resolved_level"] for row in preview["documents"]] == ["series", "volume", "chapter", "scene"]
    assert preview["documents"][2]["resolved_coordinate"]["chapter"] == 4
    assert len(preview["documents"]) == 4
    assert not (root / "stories/story-a/outline").exists() or not list((root / "stories/story-a/outline").rglob("*.yaml"))


def test_new_outline_exact_confirmation_publishes_through_core_and_verifies_index(tmp_path):
    root, app, scope, ready = _ready(tmp_path)
    plan_sha, documents = _approval(app, scope, ready)
    result = app.commands.confirm_outline_import(
        ready["import_id"], command_id="confirm-1", scope=scope,
        expected_snapshot_token=ready["snapshot_token"], approved_plan_sha256=plan_sha, documents=documents,
    )
    assert result["state"] == "VERIFIED"
    target = root / "stories/story-a/outline/chapters/volume-01/chapter-001.yaml"
    assert target.is_file()
    assert (root / "index/stories/story-a.db").is_file()
    assert not (root / "index/stories/story-b.db").exists()
    rows = SqliteIndex(root / "index/stories/story-a.db").filter_documents(
        "story-a", "main", document_type="outline", metadata_filters={"volume": 1, "chapter": 1},
    )
    assert len(rows) == 1
    verification = app.queries.get_outline_import_result(ready["import_id"], scope)
    assert verification["status"] == "passed"
    assert "target_files" not in yaml.safe_dump(verification)


def test_replacement_requires_explicit_intent_and_exposes_current_proposed_diff(tmp_path):
    root, app, scope, first_ready = _ready(tmp_path / "first")
    plan_sha, documents = _approval(app, scope, first_ready)
    app.commands.confirm_outline_import(
        first_ready["import_id"], command_id="confirm-first", scope=scope,
        expected_snapshot_token=first_ready["snapshot_token"], approved_plan_sha256=plan_sha, documents=documents,
    )
    replacement = _proposal(_document(label="SECOND", operation="replace", version_intention="auto_increment"))
    second_app = OutlineApplicationService(root, root / "index", proposal_executor=_ProposalExecutor(replacement))
    staged = second_app.commands.create_outline_upload(
        command_id="upload-2", target_scope=_scope(), original_filename="changed.md",
        media_type="text/markdown", content=b"changed",
    )
    analyzed = second_app.commands.analyze_outline_import(
        staged["import_id"], command_id="analyze-2", scope=scope,
        expected_snapshot_token=staged["snapshot_token"],
    )
    ready = second_app.commands.validate_outline_proposal(analyzed["import_id"], command_id="validate-2", scope=scope)
    assert ready["state"] == "READY_FOR_CONFIRMATION"
    preview = second_app.queries.get_outline_import_preview(ready["import_id"], scope)
    row = preview["documents"][0]
    assert row["operation"] == "replace"
    assert row["current_version"] == "1.0"
    assert row["proposed_version"] == "1.1"
    assert row["diff"]["kind"] == "replace"
    assert "Current" in row["diff"]["unified"] and "Proposed" in row["diff"]["unified"]
    plan_sha, docs = _approval(second_app, scope, ready)
    verified = second_app.commands.confirm_outline_import(
        ready["import_id"], command_id="confirm-2", scope=scope,
        expected_snapshot_token=ready["snapshot_token"], approved_plan_sha256=plan_sha, documents=docs,
    )
    assert verified["state"] == "VERIFIED"
    archived = root / "stories/story-a/outline/chapters/volume-01/deprecated/chapter-001-v1.0.yaml"
    assert archived.is_file()


def test_add_to_existing_changed_target_and_replace_missing_target_fail_validation(tmp_path):
    root, app, scope, first_ready = _ready(tmp_path / "existing")
    plan_sha, docs = _approval(app, scope, first_ready)
    app.commands.confirm_outline_import(
        first_ready["import_id"], command_id="publish", scope=scope,
        expected_snapshot_token=first_ready["snapshot_token"], approved_plan_sha256=plan_sha, documents=docs,
    )
    second = OutlineApplicationService(root, root / "index", proposal_executor=_ProposalExecutor(_proposal(_document(label="changed", operation="add"))))
    staged = second.commands.create_outline_upload(
        command_id="changed-add", target_scope=_scope(), original_filename="x.txt", media_type="text/plain", content=b"x",
    )
    analyzed = second.commands.analyze_outline_import(
        staged["import_id"], command_id="analyze", scope=scope,
        expected_snapshot_token=staged["snapshot_token"],
    )
    failed = second.commands.validate_outline_proposal(analyzed["import_id"], command_id="validate", scope=scope)
    assert failed["state"] == "VALIDATION_FAILED"

    missing_proposal = _proposal(_document("missing", chapter=99, operation="replace", version_intention="new_version"))
    missing = OutlineApplicationService(root, root / "index", proposal_executor=_ProposalExecutor(missing_proposal))
    staged = missing.commands.create_outline_upload(
        command_id="missing-replace", target_scope=_scope(), original_filename="y.txt", media_type="text/plain", content=b"y",
    )
    analyzed = missing.commands.analyze_outline_import(
        staged["import_id"], command_id="analyze-missing", scope=scope,
        expected_snapshot_token=staged["snapshot_token"],
    )
    failed = missing.commands.validate_outline_proposal(analyzed["import_id"], command_id="validate-missing", scope=scope)
    assert failed["state"] == "VALIDATION_FAILED"
    assert failed["last_error"]["code"] == "OUTLINE_REPLACE_TARGET_MISSING"


def test_proposal_change_invalidates_old_plan_preview_and_snapshot(tmp_path):
    _, app, scope, ready = _ready(tmp_path)
    old_token = ready["snapshot_token"]
    proposal = app.queries.get_outline_import_proposal(ready["import_id"], scope)
    proposal["documents"][0]["content"]["summary"] = "edited"
    edited = app.commands.update_outline_proposal(ready["import_id"], proposal, command_id="edit-after-preview", scope=scope)
    assert edited["state"] == "PROPOSAL_READY"
    assert edited["snapshot_token"] != old_token
    assert edited["plan_sha256"] is None and edited["preview_sha256"] is None
    with pytest.raises(OutlineMiddlewareError) as caught:
        app.queries.get_outline_import_preview(ready["import_id"], scope)
    assert caught.value.code == "OUTLINE_ARTIFACT_MISSING"


@pytest.mark.parametrize("mutation", ["snapshot", "plan", "document"])
def test_exact_confirmation_rejects_wrong_snapshot_plan_or_document_hash(tmp_path, mutation):
    _, app, scope, ready = _ready(tmp_path)
    plan_sha, documents = _approval(app, scope, ready)
    token = ready["snapshot_token"]
    if mutation == "snapshot":
        token = "stale"
    elif mutation == "plan":
        plan_sha = "bad"
    else:
        documents[0]["normalized_document_sha256"] = "bad"
    with pytest.raises(OutlineMiddlewareError) as caught:
        app.commands.confirm_outline_import(
            ready["import_id"], command_id=f"confirm-{mutation}", scope=scope,
            expected_snapshot_token=token, approved_plan_sha256=plan_sha, documents=documents,
        )
    assert caught.value.code in {"OUTLINE_SNAPSHOT_STALE", "OUTLINE_APPROVAL_STALE"}


def test_target_dependency_change_after_preview_is_rejected(tmp_path):
    root, app, scope, first_ready = _ready(tmp_path / "stale")
    plan_sha, docs = _approval(app, scope, first_ready)
    app.commands.confirm_outline_import(
        first_ready["import_id"], command_id="publish-first", scope=scope,
        expected_snapshot_token=first_ready["snapshot_token"], approved_plan_sha256=plan_sha, documents=docs,
    )
    replacement_proposal = _proposal(_document(label="replacement", operation="replace", version_intention="auto_increment"))
    second = OutlineApplicationService(root, root / "index", proposal_executor=_ProposalExecutor(replacement_proposal))
    staged = second.commands.create_outline_upload(
        command_id="replacement", target_scope=_scope(), original_filename="replace.txt", media_type="text/plain", content=b"replace",
    )
    analyzed = second.commands.analyze_outline_import(
        staged["import_id"], command_id="analyze-replace", scope=scope,
        expected_snapshot_token=staged["snapshot_token"],
    )
    ready = second.commands.validate_outline_proposal(analyzed["import_id"], command_id="validate-replace", scope=scope)
    plan_sha, docs = _approval(second, scope, ready)
    target = root / "stories/story-a/outline/chapters/volume-01/chapter-001.yaml"
    value = yaml.safe_load(target.read_text(encoding="utf-8"))
    value["metadata"]["source_hash"] = hashlib.sha256(b"external-change").hexdigest()
    target.write_text(yaml.safe_dump(value, allow_unicode=True, sort_keys=False), encoding="utf-8")
    with pytest.raises(OutlineMiddlewareError) as caught:
        second.commands.confirm_outline_import(
            ready["import_id"], command_id="confirm-stale", scope=scope,
            expected_snapshot_token=ready["snapshot_token"], approved_plan_sha256=plan_sha, documents=docs,
        )
    assert caught.value.code == "OUTLINE_CONFIRMATION_STALE"


def test_command_idempotency_cancel_and_scope_isolation(tmp_path):
    root = _library(tmp_path)
    app = OutlineApplicationService(root, root / "index", proposal_executor=_ProposalExecutor(_proposal(_document())))
    first = app.commands.create_outline_upload(
        command_id="same", target_scope=_scope(), original_filename="a.md", media_type="text/markdown", content=b"same",
    )
    second = app.commands.create_outline_upload(
        command_id="same", target_scope=_scope(), original_filename="a.md", media_type="text/markdown", content=b"same",
    )
    assert first == second
    with pytest.raises(OutlineMiddlewareError) as caught:
        app.commands.create_outline_upload(
            command_id="same", target_scope=_scope("story-b"), original_filename="a.md", media_type="text/markdown", content=b"same",
        )
    assert caught.value.code == "COMMAND_ID_REUSE_CONFLICT"
    scope = OutlineScope("story", "story-a", "main")
    cancelled = app.commands.cancel_outline_import(first["import_id"], command_id="cancel", scope=scope)
    assert cancelled["state"] == "CANCELLED"
    assert not (root / "index").exists()


def test_tampered_quarantine_never_reaches_outline_proposal(tmp_path):
    root = _library(tmp_path)
    app = OutlineApplicationService(root, root / "index", proposal_executor=_ProposalExecutor(_proposal(_document())))
    staged = app.commands.create_outline_upload(
        command_id="tamper", target_scope=_scope(), original_filename="a.md", media_type="text/markdown", content=b"source",
    )
    object_content = next((root / "stories/story-a/runtime/upload-intake/objects").glob("*/content.md"))
    object_content.chmod(0o600)
    object_content.write_bytes(b"tampered")
    analyzed = app.commands.analyze_outline_import(
        staged["import_id"], command_id="analyze", scope=OutlineScope("story", "story-a", "main"),
        expected_snapshot_token=staged["snapshot_token"],
    )
    assert analyzed["state"] == "ANALYSIS_FAILED"
    assert analyzed["last_error"]["code"] == "UPLOAD_INTEGRITY_FAILED"


def test_concurrent_same_upload_command_converges_on_one_interaction(tmp_path):
    root = _library(tmp_path)
    app = OutlineApplicationService(root, root / "index")

    def create():
        return app.commands.create_outline_upload(
            command_id="concurrent-upload", target_scope=_scope(), original_filename="outline.md",
            media_type="text/markdown", content=b"same source",
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: create(), range(2)))
    assert results[0] == results[1]
    assert len(list((root / "stories/story-a/runtime/upload-intake/objects").iterdir())) == 1
    assert len(list((root / "stories/story-a/runtime/outline-imports").iterdir())) == 1


def test_import_failure_preserves_core_transaction_boundary(monkeypatch, tmp_path):
    root, app, scope, ready = _ready(tmp_path)
    plan_sha, documents = _approval(app, scope, ready)
    version_map = root / "stories/story-a/registry/version-map.yaml"
    before = version_map.read_bytes()

    def fail_rebuild(*_args, **_kwargs):
        raise RuntimeError("injected index failure")

    monkeypatch.setattr(SqliteIndex, "rebuild", fail_rebuild)
    result = app.commands.confirm_outline_import(
        ready["import_id"], command_id="confirm-failure", scope=scope,
        expected_snapshot_token=ready["snapshot_token"], approved_plan_sha256=plan_sha, documents=documents,
    )
    assert result["state"] == "IMPORT_FAILED"
    assert result["production_effect"] == "core_transaction_failed"
    assert not (root / "stories/story-a/outline/chapters/volume-01/chapter-001.yaml").exists()
    assert version_map.read_bytes() == before
    assert not (root / "index/stories/story-a.db").exists()


def test_confirm_response_loss_is_reconciled_without_second_publication(monkeypatch, tmp_path):
    _, app, scope, ready = _ready(tmp_path)
    plan_sha, documents = _approval(app, scope, ready)
    original = app._save_command
    lost = {"armed": True}

    def lose_once(root, command_id, request, result):
        if command_id == "confirm-response-loss" and lost["armed"]:
            lost["armed"] = False
            raise ConnectionError("response lost after durable publication")
        return original(root, command_id, request, result)

    monkeypatch.setattr(app, "_save_command", lose_once)
    with pytest.raises(ConnectionError):
        app.commands.confirm_outline_import(
            ready["import_id"], command_id="confirm-response-loss", scope=scope,
            expected_snapshot_token=ready["snapshot_token"], approved_plan_sha256=plan_sha, documents=documents,
        )
    recovered = app.commands.confirm_outline_import(
        ready["import_id"], command_id="confirm-response-loss", scope=scope,
        expected_snapshot_token=ready["snapshot_token"], approved_plan_sha256=plan_sha, documents=documents,
    )
    assert recovered["state"] == "VERIFIED"
    assert app.queries.get_outline_import_result(ready["import_id"], scope)["status"] == "passed"
