from __future__ import annotations

import json

from novel_rag.gui_middleware import GuiApplicationService
from novel_rag.knowledge import KnowledgeScope
from novel_rag.outline_middleware import OutlineScope
from novel_rag.proposal_execution.knowledge_executor import KnowledgeProposalExecutor
from novel_rag.proposal_execution.model_client import FakeProposalModelClient
from novel_rag.proposal_execution.outline_executor import OutlineProposalExecutor
from novel_rag.runtime import RuntimeOrchestrator, runtime_snapshot
from novel_rag.runtime_service import RuntimeService
from novel_rag.writeback import production_manifest
from tests.test_author_draft_producer import ReleaseDriver
from tests.writeback_support import STORY_ID, TASK_ID, awaiting_approval_task


class JourneyReleaseDriver(ReleaseDriver):
    def execute(self, *args, **kwargs):
        outcome = super().execute(*args, **kwargs)
        if args and args[0] == "audit":
            outcome.artifacts["audit_report"]["completion"] = {"release_allowed": True}
        return outcome


def _knowledge_executor() -> KnowledgeProposalExecutor:
    semantic = {
        "schema_version": "knowledge-semantic-v0.1",
        "documents": [{
            "temporary_key": "journey-reference",
            "title": "Journey Reference",
            "knowledge_kind": "character_reference",
            "entity": "character",
            "content": "PHASE12_KNOWLEDGE_SENTINEL",
            "tags": ["journey-character"],
            "suggested_dependencies": [],
            "semantic_conflict_advisory": None,
        }],
    }
    return KnowledgeProposalExecutor(FakeProposalModelClient(json.dumps(semantic)))


def _outline_executor() -> OutlineProposalExecutor:
    semantic = {
        "schema_version": "outline-semantic-v0.1",
        "documents": [
            {"temporary_key": "series", "level": "series", "title": "Series", "content": "Series", "parent_temporary_key": None},
            {"temporary_key": "volume", "level": "volume", "title": "Volume 1", "content": "Volume", "parent_temporary_key": "series", "suggested_coordinate": {"volume": 1}},
            {"temporary_key": "chapter", "level": "chapter", "title": "Chapter 1", "content": "PHASE12_OUTLINE_SENTINEL", "parent_temporary_key": "volume", "suggested_coordinate": {"volume": 1, "chapter": 1}},
            {"temporary_key": "scene", "level": "scene", "title": "Scene 1", "content": "Scene", "parent_temporary_key": "chapter", "suggested_coordinate": {"volume": 1, "chapter": 1, "scene": 1}},
        ],
    }
    return OutlineProposalExecutor(FakeProposalModelClient(json.dumps(semantic)))


def test_complete_author_journey_uses_only_formal_boundaries(tmp_path):
    library, index, _, _ = awaiting_approval_task(tmp_path)
    runtime = RuntimeService(library, lambda _task, _story: JourneyReleaseDriver(), index_root=index)
    app = GuiApplicationService(
        library,
        runtime,
        developer_mode=True,
        index_root=index,
        outline_proposal_executor=_outline_executor(),
        knowledge_proposal_executor=_knowledge_executor(),
    )

    # Bookshelf -> create project -> READY -> Project Home.
    assert any(row["story_id"] == STORY_ID for row in app.queries.list_books()["books"])
    created = app.projects.commands.create_project({
        "command_id": "phase12-create-project",
        "project": {"story_id": "phase12-created", "title": "Phase 12", "initial_timeline_id": "main"},
    })
    assert created["state"] == "READY"
    assert app.queries.get_book_home(STORY_ID)["story"]["story_id"] == STORY_ID

    # External Outline -> editable Proposal -> validation/diff -> exact confirmation.
    outline_scope = OutlineScope("story", STORY_ID, "main")
    formal = app.outlines.queries.get_formal_outline(outline_scope)
    assert formal["document_count"] == 0
    staged_outline = app.outlines.commands.create_outline_upload(
        command_id="phase12-outline-upload",
        target_scope=outline_scope.as_dict(),
        original_filename="outline.md",
        media_type="text/markdown",
        content=b"phase 12 outline",
    )
    analyzed_outline = app.outlines.commands.analyze_outline_import(
        staged_outline["import_id"], command_id="phase12-outline-analyze", scope=outline_scope,
        expected_snapshot_token=staged_outline["snapshot_token"],
    )
    ready_outline = app.outlines.commands.validate_outline_proposal(
        analyzed_outline["import_id"], command_id="phase12-outline-validate", scope=outline_scope,
    )
    assert ready_outline["state"] == "READY_FOR_CONFIRMATION"
    outline_preview = app.outlines.queries.get_outline_import_preview(analyzed_outline["import_id"], outline_scope)
    outline_documents = [{
        "proposal_document_id": row["proposal_document_id"],
        "normalized_document_sha256": row["normalized_document_sha256"],
    } for row in outline_preview["documents"]]
    outline_result = app.outlines.commands.confirm_outline_import(
        analyzed_outline["import_id"],
        command_id="phase12-outline-confirm",
        scope=outline_scope,
        expected_snapshot_token=ready_outline["snapshot_token"],
        approved_plan_sha256=outline_preview["outline_import_plan_sha256"],
        documents=outline_documents,
    )
    assert outline_result["state"] == "VERIFIED"

    # Upload Reference -> Proposal -> exact confirmation -> Library retrieval.
    knowledge_scope = KnowledgeScope("story", STORY_ID, "main")
    staged = app.knowledge.commands.create_upload(
        command_id="phase12-knowledge-upload",
        scope_kind="story",
        story_id=STORY_ID,
        timeline_id="main",
        filename="journey.md",
        media_type="text/markdown",
        content=b"phase 12 reference",
    )
    analyzed = app.knowledge.commands.analyze_import(
        staged["import_id"], command_id="phase12-knowledge-analyze",
        scope=knowledge_scope, expected_snapshot_token=staged["snapshot_token"],
    )
    ready_knowledge = app.knowledge.commands.validate_proposal(
        analyzed["import_id"], command_id="phase12-knowledge-validate", scope=knowledge_scope,
    )
    plan = app.knowledge.core.get_artifact(analyzed["import_id"], "resolved-plan", scope=knowledge_scope)
    knowledge_documents = [{
        "proposal_document_id": row["proposal_document_id"],
        "normalized_document_sha256": row["normalized_document_sha256"],
    } for row in plan["documents"]]
    published = app.knowledge.commands.confirm_reference_import(
        analyzed["import_id"], command_id="phase12-knowledge-confirm", scope=knowledge_scope,
        expected_snapshot_token=ready_knowledge["snapshot_token"],
        approved_plan_sha256=ready_knowledge["plan_sha256"], documents=knowledge_documents,
    )
    assert published["state"] == "VERIFIED"
    documents = app.knowledge.queries.get_document_library(knowledge_scope)
    assert any(row["title"] == "Journey Reference" for row in documents)

    # Generated/revised draft -> local autosave -> submit_author_edit -> Full Audit.
    before_submit = app.queries.get_task_snapshot(STORY_ID, "main", TASK_ID)
    active = before_submit["active_draft"]
    content = app.queries.get_content(STORY_ID, "main", TASK_ID, active["artifact_id"])["content"]
    edited_content = content.rstrip() + "\n\nPHASE12_AUTHOR_EDIT_SENTINEL\n"
    saved = app.editor_workspace.save(
        STORY_ID, "main", TASK_ID,
        expected_workspace_revision=0,
        base_artifact_id=active["artifact_id"],
        base_sha256=active["sha256"],
        editor_content=edited_content,
    )
    assert saved["workspace"]["production_effect"] is False
    reloaded = GuiApplicationService(
        library, runtime, developer_mode=True, index_root=index,
        outline_proposal_executor=_outline_executor(),
        knowledge_proposal_executor=_knowledge_executor(),
    )
    assert reloaded.editor_workspace.get(STORY_ID, "main", TASK_ID)["workspace"]["editor_content"] == edited_content
    submitted = reloaded.editor_workspace.submit(
        command_id="phase12-author-submit",
        story_id=STORY_ID,
        timeline_id="main",
        task_id=TASK_ID,
        expected_snapshot_token=before_submit["snapshot_token"],
        base_artifact_id=active["artifact_id"],
        base_draft_sha256=active["sha256"],
        edited_content=edited_content,
    )
    assert submitted["command_receipt"]["dispatch_state"] == "resolved"
    audited = reloaded.queries.get_task_snapshot(STORY_ID, "main", TASK_ID)
    assert audited["runtime_state"] == "AWAITING_USER_APPROVAL"
    assert audited["active_draft"]["producer"] == "author"
    assert reloaded.queries.get_review_view(STORY_ID, "main", TASK_ID)["audit"]["release_allowed"] is True

    # Exact approval -> State Delta/Writeback -> formal prose verification.
    isolated_before_writeback = production_manifest(library, index, STORY_ID)
    approved = reloaded.commands.approve_draft(
        command_id="phase12-exact-approval",
        story_id=STORY_ID,
        timeline_id="main",
        task_id=TASK_ID,
        snapshot_token=audited["snapshot_token"],
        draft_sha256=audited["active_draft"]["sha256"],
    )
    assert approved["command_receipt"]["result"]["runtime_result"]["status"] == "WRITEBACK_COMMITTED"
    final_snapshot = runtime_snapshot(runtime.store.load(TASK_ID, story_id=STORY_ID))["runtime_snapshot"]
    assert final_snapshot["state"] == "WRITEBACK_COMMITTED"
    assert production_manifest(library, index, STORY_ID) != isolated_before_writeback
    history_text = "\n".join(path.read_text(encoding="utf-8") for path in (library / "stories" / STORY_ID / "history").rglob("*.yaml"))
    assert "PHASE12_AUTHOR_EDIT_SENTINEL" in history_text
    detail = app.knowledge.queries.get_document_detail(knowledge_scope, documents[0]["document_id"])
    assert "PHASE12_KNOWLEDGE_SENTINEL" in detail["content"]

    # Developer Mode remains a server-authorized, read-only evidence projection.
    overview = reloaded.diagnostics.get_overview(STORY_ID, "main")
    assert overview["developer_capability_enabled"] is True
    assert any(row["task_id"] == TASK_ID for row in overview["tasks"])
