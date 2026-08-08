from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import yaml

import novel_rag.outline as outline_module
import novel_rag.outline_middleware.planning as outline_planning_module
from novel_rag.outline import import_outline_documents, normalize_sources
from novel_rag.outline_middleware import OutlineApplicationService, OutlineMiddlewareError, OutlineScope
from novel_rag.scaffold import create_story


FIXTURES = Path(__file__).parent / "fixtures" / "outline"


@pytest.fixture(autouse=True)
def _allow_pytest_workspace(monkeypatch, tmp_path):
    """Keep the production workspace guard intact while authorizing this isolated fixture root."""
    original_guard = outline_module.ensure_within_workspace
    monkeypatch.setattr(
        outline_module,
        "ensure_within_workspace",
        lambda path, *, workspace_root=tmp_path.resolve(): original_guard(path, workspace_root=workspace_root),
    )
    monkeypatch.setattr(outline_module, "WORKSPACE_ROOT", tmp_path.resolve())
    monkeypatch.setattr(outline_planning_module, "WORKSPACE_ROOT", tmp_path.resolve())


def _write_yaml(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(value, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _formal_library(tmp_path: Path) -> tuple[Path, OutlineApplicationService, OutlineScope]:
    root = tmp_path / "library"
    _write_yaml(root / "registry/layout.yaml", {"layout_version": "2.0"})
    _write_yaml(root / "registry/stories.yaml", {"stories": []})
    _write_yaml(root / "shared/registry/module-defaults.yaml", {"modules": []})
    _write_yaml(root / "shared/registry/version-map.yaml", {"versions": []})
    create_story(root, story_id="story-a", title="Story A")
    source = tmp_path / "formal-multi-level.md"
    source.write_bytes((FIXTURES / "multi-level.md").read_bytes())
    documents = normalize_sources(
        [source],
        workspace_root=tmp_path,
        story_id="story-a",
        timeline_id="main",
    )
    import_outline_documents(root, root / "index", documents)
    return root, OutlineApplicationService(root, root / "index"), OutlineScope("story", "story-a", "main")


def _production_snapshot(root: Path) -> dict[str, str]:
    protected = [
        root / "stories/story-a/outline",
        root / "stories/story-a/registry/version-map.yaml",
        root / "index/stories/story-a.db",
    ]
    result: dict[str, str] = {}
    for target in protected:
        paths = [target] if target.is_file() else sorted(path for path in target.rglob("*") if path.is_file())
        for path in paths:
            result[str(path.relative_to(root))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def _replace_formal_chapter(root: Path) -> None:
    source = root / "replacement-chapter.txt"
    source.write_text("章节：\n1. 正式大纲已由另一个合法事务更新。", encoding="utf-8")
    replacement = normalize_sources(
        [source],
        workspace_root=root,
        story_id="story-a",
        timeline_id="main",
        level="chapter",
        volume=4,
        chapter=18,
    )
    import_outline_documents(root, root / "index", replacement, replace=True)


def test_formal_outline_read_model_exposes_authoritative_nested_hierarchy(tmp_path):
    _, app, scope = _formal_library(tmp_path)

    view = app.queries.get_formal_outline(scope)

    assert view["schema_version"] == "formal-outline-read-v0.1"
    assert view["target_scope"] == scope.as_dict()
    assert view["document_count"] == 4
    assert [row["level"] for row in view["hierarchy"]["series"]] == ["series"]
    volume = view["hierarchy"]["volumes"][0]
    assert volume["document"]["coordinate"] == {"volume": 4}
    assert volume["chapters"][0]["document"]["coordinate"] == {"volume": 4, "chapter": 18}
    assert volume["chapters"][0]["scenes"][0]["coordinate"] == {"volume": 4, "chapter": 18, "scene": 2}
    assert view["actions"][0]["command"] == "create_outline_edit_proposal"
    assert "path" not in yaml.safe_dump(view)


def test_create_edit_proposal_is_idempotent_and_does_not_mutate_production(tmp_path):
    root, app, scope = _formal_library(tmp_path)
    before = _production_snapshot(root)
    formal = app.queries.get_formal_outline(scope)

    first = app.commands.create_outline_edit_proposal(
        command_id="edit-current-outline",
        scope=scope,
        expected_outline_snapshot_token=formal["outline_snapshot_token"],
    )
    second = app.commands.create_outline_edit_proposal(
        command_id="edit-current-outline",
        scope=scope,
        expected_outline_snapshot_token=formal["outline_snapshot_token"],
    )

    assert first == second
    assert first["state"] == "PROPOSAL_READY"
    assert first["source_kind"] == "formal_outline"
    assert first["formal_outline_snapshot_token"] == formal["outline_snapshot_token"]
    assert {row["command"] for row in first["actions"]} == {
        "update_outline_proposal", "validate_outline_proposal", "cancel_outline_import",
    }
    proposal = app.queries.get_outline_import_proposal(first["import_id"], scope)
    assert len(proposal["documents"]) == 4
    assert all(row["operation_intention"] == "replace" for row in proposal["documents"])
    assert all(row["version_intention"] == "auto_increment" for row in proposal["documents"])
    assert _production_snapshot(root) == before


def test_formal_edit_proposal_reuses_existing_validation_and_preview_chain(tmp_path):
    root, app, scope = _formal_library(tmp_path)
    before = _production_snapshot(root)
    formal = app.queries.get_formal_outline(scope)
    created = app.commands.create_outline_edit_proposal(
        command_id="edit-and-validate",
        scope=scope,
        expected_outline_snapshot_token=formal["outline_snapshot_token"],
    )
    proposal = app.queries.get_outline_import_proposal(created["import_id"], scope)
    chapter = next(row for row in proposal["documents"] if row["level"] == "chapter")
    chapter["content"]["outline"]["summary"] = "作者修改后的章节大纲"
    updated = app.commands.update_outline_proposal(
        created["import_id"], proposal, command_id="edit-chapter-outline", scope=scope,
    )

    ready = app.commands.validate_outline_proposal(
        updated["import_id"], command_id="validate-formal-edit", scope=scope,
    )

    assert ready["state"] == "READY_FOR_CONFIRMATION"
    preview = app.queries.get_outline_import_preview(created["import_id"], scope)
    assert len(preview["documents"]) == 4
    changed = next(row for row in preview["documents"] if row["resolved_level"] == "chapter")
    assert changed["operation"] == "replace"
    assert changed["current_version"] == "1.0"
    assert changed["proposed_version"] == "1.1"
    assert all(row["operation"] == "unchanged" for row in preview["documents"] if row is not changed)
    assert _production_snapshot(root) == before


def test_formal_edit_interaction_becomes_stale_after_version_change(tmp_path):
    root, app, scope = _formal_library(tmp_path)
    formal = app.queries.get_formal_outline(scope)
    created = app.commands.create_outline_edit_proposal(
        command_id="edit-before-external-change",
        scope=scope,
        expected_outline_snapshot_token=formal["outline_snapshot_token"],
    )
    _replace_formal_chapter(root)

    stale = app.queries.get_outline_import_snapshot(created["import_id"], scope)

    assert stale["state"] == "FORMAL_STALE"
    assert stale["last_error"]["code"] == "OUTLINE_FORMAL_STALE"
    assert [row["command"] for row in stale["actions"]] == ["cancel_outline_import"]
    with pytest.raises(OutlineMiddlewareError) as caught:
        app.commands.validate_outline_proposal(
            created["import_id"], command_id="validate-stale", scope=scope,
        )
    assert caught.value.code == "OUTLINE_FORMAL_STALE"


def test_create_edit_proposal_rejects_stale_formal_identity(tmp_path):
    root, app, scope = _formal_library(tmp_path)
    old = app.queries.get_formal_outline(scope)
    _replace_formal_chapter(root)

    with pytest.raises(OutlineMiddlewareError) as caught:
        app.commands.create_outline_edit_proposal(
            command_id="edit-stale-version",
            scope=scope,
            expected_outline_snapshot_token=old["outline_snapshot_token"],
        )

    assert caught.value.code == "OUTLINE_FORMAL_STALE"
