from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from novel_rag.gui_middleware import GuiApplicationService
from novel_rag.knowledge import KnowledgeError, KnowledgeScope
from novel_rag.outline_middleware import OutlineMiddlewareError, OutlineScope
from novel_rag.proposal_execution.knowledge_executor import KnowledgeProposalExecutor
from novel_rag.proposal_execution.model_client import FakeProposalModelClient
from novel_rag.proposal_execution.outline_executor import OutlineProposalExecutor
from novel_rag.runtime import RuntimeStore
from novel_rag.upload_intake import UploadIntakeError


class ReadOnlyRuntime:
    def __init__(self, library_root: Path) -> None:
        self.store = RuntimeStore(library_root)

    def list(self, *, story_id=None, status=None):
        return {"runtime_tasks": self.store.list_tasks(story_id=story_id, status=status)}


def _library(root: Path) -> None:
    (root / "registry").mkdir(parents=True)
    (root / "registry/layout.yaml").write_text(yaml.safe_dump({"layout_version": "2.0"}), encoding="utf-8")
    (root / "registry/stories.yaml").write_text(yaml.safe_dump({"stories": []}), encoding="utf-8")
    (root / "shared/registry").mkdir(parents=True)
    (root / "shared/registry/module-defaults.yaml").write_text("modules: []\n", encoding="utf-8")
    (root / "shared/registry/version-map.yaml").write_text("versions: []\n", encoding="utf-8")


def _project(command_id: str, story_id: str) -> dict:
    return {
        "command_id": command_id,
        "project": {"title": story_id, "story_id": story_id, "initial_timeline_id": "main"},
    }


def _outline_executor() -> OutlineProposalExecutor:
    semantic = {"schema_version": "outline-semantic-v0.1", "documents": [{
        "temporary_key": "chapter-one", "title": "Chapter One", "level": "chapter",
        "content": "CROSS_DOMAIN_OUTLINE", "parent_temporary_key": None,
        "suggested_coordinate": {"volume": 1, "chapter": 1},
    }]}
    return OutlineProposalExecutor(FakeProposalModelClient(json.dumps(semantic)))


def _knowledge_executor() -> KnowledgeProposalExecutor:
    semantic = {"schema_version": "knowledge-semantic-v0.1", "documents": [{
        "temporary_key": "reference-one", "title": "Reference One",
        "knowledge_kind": "character_reference", "entity": "character",
        "content": "CROSS_DOMAIN_KNOWLEDGE", "tags": ["cross-character"],
        "suggested_dependencies": [], "semantic_conflict_advisory": None,
    }]}
    return KnowledgeProposalExecutor(FakeProposalModelClient(json.dumps(semantic)))


def test_project_outline_knowledge_journey_shares_intake_and_preserves_story_isolation(tmp_path):
    library = tmp_path / "library"
    _library(library)
    app = GuiApplicationService(
        library,
        ReadOnlyRuntime(library),
        outline_proposal_executor=_outline_executor(),
        knowledge_proposal_executor=_knowledge_executor(),
    )
    assert app.outlines.upload_intake is app.uploads
    assert app.knowledge.core.upload_intake is app.uploads
    assert app.projects.commands.create_project(_project("project-a", "story-a"))["state"] == "READY"
    assert app.projects.commands.create_project(_project("project-b", "story-b"))["state"] == "READY"

    outline_scope = OutlineScope("story", "story-a", "main")
    outline = app.outlines.commands.create_outline_upload(
        command_id="outline-upload", target_scope=outline_scope.as_dict(), original_filename="outline.md",
        media_type="text/markdown", content=b"outline source",
    )
    outline_upload_id = outline["source_upload_id"]
    outline_upload_sha256 = outline["source_upload_sha256"]
    outline_intent = app.uploads.resolve_upload(
        outline_upload_id, expected_scope=outline_scope.as_dict(),
        expected_intent="outline_import", expected_sha256=outline_upload_sha256,
    ).receipt["upload_intent"]
    analyzed = app.outlines.commands.analyze_outline_import(
        outline["import_id"], command_id="outline-analyze", scope=outline_scope,
        expected_snapshot_token=outline["snapshot_token"],
    )
    proposal = app.outlines.queries.get_outline_import_proposal(outline["import_id"], outline_scope)
    proposal["documents"][0]["title"] = "Author Edited Chapter One"
    app.outlines.commands.update_outline_proposal(
        outline["import_id"], proposal, command_id="outline-edit", scope=outline_scope,
    )
    ready = app.outlines.commands.validate_outline_proposal(
        outline["import_id"], command_id="outline-validate", scope=outline_scope,
    )
    preview = app.outlines.queries.get_outline_import_preview(outline["import_id"], outline_scope)
    outline_docs = [{
        "proposal_document_id": row["proposal_document_id"],
        "normalized_document_sha256": row["normalized_document_sha256"],
    } for row in preview["documents"]]
    verified = app.outlines.commands.confirm_outline_import(
        outline["import_id"], command_id="outline-confirm", scope=outline_scope,
        expected_snapshot_token=ready["snapshot_token"],
        approved_plan_sha256=preview["outline_import_plan_sha256"], documents=outline_docs,
    )
    assert analyzed["state"] == "PROPOSAL_READY" and verified["state"] == "VERIFIED"

    knowledge_scope = KnowledgeScope("story", "story-a", "main")
    knowledge = app.knowledge.commands.create_upload(
        command_id="knowledge-upload", scope_kind="story", story_id="story-a", timeline_id="main",
        filename="reference.md", media_type="text/markdown", content=b"knowledge source",
    )
    knowledge_intent = knowledge["upload"]["intake_receipt"]["upload_intent"]
    app.knowledge.commands.analyze_import(
        knowledge["import_id"], command_id="knowledge-analyze",
        scope=knowledge_scope, expected_snapshot_token=knowledge["snapshot_token"],
    )
    knowledge_proposal = app.knowledge.queries.get_import_proposal(knowledge["import_id"], knowledge_scope)
    knowledge_proposal["documents"][0]["title"] = "Author Edited Reference"
    app.knowledge.commands.update_proposal(
        knowledge["import_id"], knowledge_proposal, command_id="knowledge-edit", scope=knowledge_scope,
    )
    ready = app.knowledge.commands.validate_proposal(
        knowledge["import_id"], command_id="knowledge-validate", scope=knowledge_scope,
    )
    preview = app.knowledge.queries.get_import_preview(knowledge["import_id"], knowledge_scope)
    knowledge_docs = [{
        "proposal_document_id": row["proposal_document_id"],
        "normalized_document_sha256": row["normalized_document_sha256"],
    } for row in preview["documents"]]
    verified = app.knowledge.commands.confirm_reference_import(
        knowledge["import_id"], command_id="knowledge-confirm", scope=knowledge_scope,
        expected_snapshot_token=ready["snapshot_token"],
        approved_plan_sha256=preview["import_plan_sha256"], documents=knowledge_docs,
    )
    assert verified["state"] == "VERIFIED"

    assert {outline_intent, knowledge_intent} == {"outline_import", "knowledge_import"}
    assert len(list((library / "stories/story-a/runtime/upload-intake/objects").iterdir())) == 2
    assert (library / "stories/story-a/outline/chapters/volume-01/chapter-001.yaml").is_file()
    assert app.knowledge.queries.get_document_library(knowledge_scope)[0]["title"] == "Author Edited Reference"

    story_b_upload_scope = {"kind": "story", "story_id": "story-b", "timeline_id": "main"}
    with pytest.raises(UploadIntakeError):
        app.uploads.resolve_upload(
            outline_upload_id, expected_scope=story_b_upload_scope,
            expected_intent="outline_import", expected_sha256=outline_upload_sha256,
        )
    with pytest.raises(OutlineMiddlewareError):
        app.outlines.queries.get_outline_import_snapshot(outline["import_id"], OutlineScope("story", "story-b", "main"))
    with pytest.raises(KnowledgeError):
        app.knowledge.queries.get_import_snapshot(knowledge["import_id"], KnowledgeScope("story", "story-b", "main"))
    assert app.knowledge.queries.get_document_library(KnowledgeScope("story", "story-b", "main")) == []
    assert not (library / "stories/story-b/outline/chapters/volume-01/chapter-001.yaml").exists()
