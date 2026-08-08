from __future__ import annotations

import copy
import hashlib
from pathlib import Path

import pytest
import yaml

from novel_rag.index import SqliteIndex, rebuild_scope_index_atomically, search_isolated
from novel_rag.knowledge import KnowledgeError, KnowledgeScope, KnowledgeService
from novel_rag.knowledge.contracts import snapshot_token
from novel_rag.knowledge.contracts import SHARED_IMPORT_CAPABILITY
from novel_rag.knowledge.transaction import build_exact_approval, publish
from novel_rag.knowledge_middleware import KnowledgeApplicationService
from novel_rag.knowledge_middleware.contracts import LogicalScopeRequest
from novel_rag.scaffold import create_story


def write_yaml(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(value, allow_unicode=True, sort_keys=False), encoding="utf-8")


def initialize_library(root: Path, stories=("fixture-story", "other-story")) -> None:
    write_yaml(root / "registry/layout.yaml", {"layout_version": "2.0"})
    write_yaml(root / "registry/stories.yaml", {"stories": []})
    write_yaml(root / "shared/registry/module-defaults.yaml", {"modules": []})
    write_yaml(root / "shared/registry/version-map.yaml", {"versions": []})
    for story in stories:
        create_story(root, story_id=story, title=story)


def proposal(import_id: str, source_hash: str, content: str = "REF_SENTINEL 人物参考事实") -> dict:
    return {
        "import_id": import_id,
        "source_upload_sha256": source_hash,
        "documents": [{
            "proposal_document_id": "shirou-reference",
            "title": "士郎参考资料",
            "knowledge_kind": "character_reference",
            "proposed_document_type": "reference",
            "entity": "character",
            "metadata": {"character_ids": ["shirou"]},
            "normalized_content": content,
            "document_key_intention": "reference-character-shirou",
            "semantic_conflict_advisories": [],
            "retrieval_queries": ["REF_SENTINEL"],
            "included": True,
        }],
    }


def staged_service(tmp_path: Path):
    initialize_library(tmp_path)
    service = KnowledgeService(tmp_path, tmp_path / "index")
    snapshot = service.create_upload(
        command_id="upload-1", scope_kind="story", story_id="fixture-story", timeline_id="main",
        filename="notes.md", media_type="text/markdown", content="人物资料".encode(),
    )
    scope = KnowledgeScope("story", "fixture-story", "main")
    return service, scope, snapshot


def test_upload_is_quarantined_and_command_is_idempotent(tmp_path):
    service, scope, first = staged_service(tmp_path)
    second = service.create_upload(
        command_id="upload-1", scope_kind="story", story_id="fixture-story", timeline_id="main",
        filename="notes.md", media_type="text/markdown", content="人物资料".encode(),
    )
    assert first == second
    assert not list((tmp_path / "stories/fixture-story/reference").rglob("*.yaml"))
    assert not (tmp_path / "index/stories/fixture-story.db").exists()
    root = tmp_path / "stories/fixture-story/runtime/upload-intake/objects"
    assert list(root.iterdir())
    assert first["upload"]["intake_receipt"]["upload_intent"] == "knowledge_import"
    with pytest.raises(KnowledgeError, match="不同请求") as error:
        service.create_upload(
            command_id="upload-1", scope_kind="story", story_id="fixture-story", timeline_id="main",
            filename="notes.md", media_type="text/markdown", content=b"changed",
        )
    assert error.value.code == "COMMAND_ID_REUSE_CONFLICT"

    with pytest.raises(KnowledgeError) as error:
        service.create_upload(
            command_id="upload-1", scope_kind="story", story_id="fixture-story", timeline_id="main",
            filename="renamed.md", media_type="text/markdown", content="人物资料".encode(),
        )
    assert error.value.code == "COMMAND_ID_REUSE_CONFLICT"


@pytest.mark.parametrize("filename", ["../evil.md", "folder/evil.md", "folder\\evil.md"])
def test_upload_rejects_path_traversal(tmp_path, filename):
    initialize_library(tmp_path, stories=("fixture-story",))
    service = KnowledgeService(tmp_path, tmp_path / "index")
    with pytest.raises(KnowledgeError) as error:
        service.create_upload(
            command_id=f"bad-{hashlib.sha256(filename.encode()).hexdigest()}", scope_kind="story",
            story_id="fixture-story", timeline_id="main", filename=filename,
            media_type="text/markdown", content=b"safe",
        )
    assert error.value.code == "KNOWLEDGE_UPLOAD_UNSAFE_FILENAME"


def test_proposal_edit_invalidates_validation_plan_preview_and_approval(tmp_path):
    service, scope, snapshot = staged_service(tmp_path)
    value = proposal(snapshot["import_id"], snapshot["source_upload_sha256"])
    ready = service.update_proposal(snapshot["import_id"], value, command_id="proposal-1", scope=scope)
    validated = service.validate_proposal(snapshot["import_id"], command_id="validate-1", scope=scope)
    assert validated["state"] == "READY_FOR_CONFIRMATION"
    old_plan = validated["plan_sha256"]
    value["documents"][0]["normalized_content"] = "REF_SENTINEL 已由用户修改"
    edited = service.update_proposal(snapshot["import_id"], value, command_id="proposal-2", scope=scope)
    assert edited["state"] == "PROPOSAL_READY"
    assert edited["proposal_sha256"] != ready["proposal_sha256"]
    assert edited["validation_sha256"] is None
    assert edited["plan_sha256"] is None
    assert edited["approval_sha256"] is None
    assert old_plan is not None


def test_server_owned_split_preserves_update_identity_boundary(tmp_path):
    service, scope, snapshot = staged_service(tmp_path)
    value = proposal(
        snapshot["import_id"],
        snapshot["source_upload_sha256"],
        content="前半资料\n后半资料",
    )
    ready = service.update_proposal(snapshot["import_id"], value, command_id="proposal-1", scope=scope)
    client_added = copy.deepcopy(value)
    client_added["documents"].append({
        **copy.deepcopy(client_added["documents"][0]),
        "proposal_document_id": "client-owned-id",
    })
    with pytest.raises(KnowledgeError) as client_identity:
        service.update_proposal(
            snapshot["import_id"],
            client_added,
            command_id="client-add",
            scope=scope,
            expected_snapshot_token=ready["snapshot_token"],
        )
    assert client_identity.value.code == "KNOWLEDGE_PROPOSAL_ID_INVALID"

    split = service.split_proposal_document(
        snapshot["import_id"],
        proposal_document_id="shirou-reference",
        split_offset=5,
        command_id="split-1",
        scope=scope,
        expected_snapshot_token=ready["snapshot_token"],
    )
    proposal_value = service.get_artifact(snapshot["import_id"], "proposal", scope=scope)
    rows = proposal_value["documents"]

    assert split["state"] == "PROPOSAL_READY"
    assert [row["normalized_content"] for row in rows] == ["前半资料\n", "后半资料"]
    assert rows[0]["proposal_document_id"] == "shirou-reference"
    assert rows[1]["proposal_document_id"].startswith("knowledge-")
    assert rows[1]["document_key_intention"] == rows[1]["proposal_document_id"]
    assert service.split_proposal_document(
        snapshot["import_id"],
        proposal_document_id="shirou-reference",
        split_offset=5,
        command_id="split-1",
        scope=scope,
        expected_snapshot_token=ready["snapshot_token"],
    ) == split

    edited_rows = [
        {
            key: row.get(key)
            for key in (
                "proposal_document_id", "title", "knowledge_kind", "entity",
                "normalized_content", "document_key_intention", "version_intention",
                "retrieval_queries", "included",
            )
        }
        for row in rows
    ]
    edited_rows[1]["included"] = False
    updated = service.update_proposal(
        snapshot["import_id"],
        {"documents": edited_rows},
        command_id="proposal-2",
        scope=scope,
        expected_snapshot_token=split["snapshot_token"],
    )
    assert updated["state"] == "PROPOSAL_READY"


def test_split_rejects_stale_snapshot_and_non_text_content(tmp_path):
    service, scope, snapshot = staged_service(tmp_path)
    value = proposal(snapshot["import_id"], snapshot["source_upload_sha256"])
    ready = service.update_proposal(snapshot["import_id"], value, command_id="proposal-1", scope=scope)
    with pytest.raises(KnowledgeError) as stale:
        service.split_proposal_document(
            snapshot["import_id"], proposal_document_id="shirou-reference", split_offset=2,
            command_id="split-stale", scope=scope, expected_snapshot_token="stale",
        )
    assert stale.value.code == "KNOWLEDGE_SNAPSHOT_STALE"

    value["documents"][0]["normalized_content"] = {"facts": ["one", "two"]}
    changed = service.update_proposal(snapshot["import_id"], value, command_id="proposal-2", scope=scope)
    with pytest.raises(KnowledgeError) as unsupported:
        service.split_proposal_document(
            snapshot["import_id"], proposal_document_id="shirou-reference", split_offset=1,
            command_id="split-json", scope=scope, expected_snapshot_token=changed["snapshot_token"],
        )
    assert unsupported.value.code == "KNOWLEDGE_SPLIT_UNSUPPORTED"


def test_exact_reference_publish_indexes_only_target_story(tmp_path):
    service, scope, snapshot = staged_service(tmp_path)
    value = proposal(snapshot["import_id"], snapshot["source_upload_sha256"])
    service.update_proposal(snapshot["import_id"], value, command_id="proposal-1", scope=scope)
    ready = service.validate_proposal(snapshot["import_id"], command_id="validate-1", scope=scope)
    plan = service.get_artifact(snapshot["import_id"], "resolved-plan", scope=scope)
    approved_documents = [{
        "proposal_document_id": row["proposal_document_id"],
        "normalized_document_sha256": row["normalized_document_sha256"],
    } for row in plan["documents"]]
    other_db = tmp_path / "index/stories/other-story.db"
    other_db.parent.mkdir(parents=True, exist_ok=True)
    other_db.write_bytes(b"other-story-sentinel")
    other_before = hashlib.sha256(other_db.read_bytes()).hexdigest()
    result = service.confirm_reference_import(
        snapshot["import_id"], command_id="publish-1", scope=scope,
        expected_snapshot_token=ready["snapshot_token"],
        approved_plan_sha256=ready["plan_sha256"], documents=approved_documents,
    )
    assert result["state"] == "VERIFIED"
    assert result["production_effect"] == "commit_verified"
    assert hashlib.sha256(other_db.read_bytes()).hexdigest() == other_before
    target = tmp_path / "stories/fixture-story/reference/characters/reference-character-shirou.yaml"
    assert target.is_file()
    rows = SqliteIndex(tmp_path / "index/stories/fixture-story.db").search(
        "REF_SENTINEL", "fixture-story", "main", document_types=["reference"],
    )
    assert [row.document_id for row in rows] == ["reference-character-shirou-v1.0"]
    verification = service.get_artifact(snapshot["import_id"], "verification", scope=scope)
    assert verification["cross_story_leaks"] == 0
    assert verification["runtime_artifact_indexed"] == 0
    assert verification["deprecated_retrieved"] == 0
    assert verification["draft_retrieved"] == 0
    assert verification["unapproved_proposal_indexed"] == 0
    assert verification["quarantine_upload_indexed"] == 0


def test_stale_plan_or_snapshot_cannot_publish(tmp_path):
    service, scope, snapshot = staged_service(tmp_path)
    value = proposal(snapshot["import_id"], snapshot["source_upload_sha256"])
    service.update_proposal(snapshot["import_id"], value, command_id="proposal-1", scope=scope)
    ready = service.validate_proposal(snapshot["import_id"], command_id="validate-1", scope=scope)
    plan = service.get_artifact(snapshot["import_id"], "resolved-plan", scope=scope)
    docs = [{
        "proposal_document_id": row["proposal_document_id"],
        "normalized_document_sha256": row["normalized_document_sha256"],
    } for row in plan["documents"]]
    with pytest.raises(KnowledgeError) as error:
        service.approve_knowledge_publish(
            snapshot["import_id"], command_id="publish-stale", scope=scope,
            expected_snapshot_token="stale", approved_plan_sha256=ready["plan_sha256"], documents=docs,
        )
    assert error.value.code == "KNOWLEDGE_SNAPSHOT_STALE"
    with pytest.raises(KnowledgeError) as error:
        service.approve_knowledge_publish(
            snapshot["import_id"], command_id="publish-bad-plan", scope=scope,
            expected_snapshot_token=ready["snapshot_token"], approved_plan_sha256="bad", documents=docs,
        )
    assert error.value.code == "KNOWLEDGE_APPROVAL_STALE"


def test_scoped_atomic_index_rejects_cross_scope_documents(tmp_path):
    from novel_rag.documents import RagDocument

    document = RagDocument(tmp_path / "wrong.yaml", {
        "document_id": "wrong-v1.0", "story_id": "wrong", "timeline_id": "main",
        "document_type": "reference", "title": "wrong", "status": "active", "version": "1.0",
    }, {"knowledge": {"content": "wrong"}})
    with pytest.raises(ValueError, match="越过目标 scope"):
        rebuild_scope_index_atomically(tmp_path / "index", [document], story_id="fixture-story")


def ready_plan(tmp_path: Path):
    service, scope, snapshot = staged_service(tmp_path)
    value = proposal(snapshot["import_id"], snapshot["source_upload_sha256"])
    service.update_proposal(snapshot["import_id"], value, command_id="proposal-1", scope=scope)
    service.validate_proposal(snapshot["import_id"], command_id="validate-1", scope=scope)
    plan = service.get_artifact(snapshot["import_id"], "resolved-plan", scope=scope)
    docs = [{
        "proposal_document_id": row["proposal_document_id"],
        "normalized_document_sha256": row["normalized_document_sha256"],
    } for row in plan["documents"]]
    approval = build_exact_approval(plan, approved_plan_sha256=plan["import_plan_sha256"], documents=docs)
    root = tmp_path / "stories/fixture-story/runtime/knowledge-imports" / snapshot["import_id"]
    return service, scope, snapshot, plan, approval, root


@pytest.mark.parametrize("failure_after", [-1, 0, 1, 2])
def test_publish_failure_injection_rolls_back_documents_registry_and_index(tmp_path, failure_after):
    _, _, _, plan, approval, root = ready_plan(tmp_path)
    version_path = tmp_path / "stories/fixture-story/registry/version-map.yaml"
    before_version = version_path.read_bytes()
    with pytest.raises(KnowledgeError) as error:
        publish(
            tmp_path, tmp_path / "index", plan, approval,
            transaction_root=root / f"failure-{failure_after}",
            simulate_failure_after=failure_after,
        )
    assert error.value.code == "KNOWLEDGE_SIMULATED_FAILURE"
    assert version_path.read_bytes() == before_version
    assert not (tmp_path / "stories/fixture-story/reference/characters/reference-character-shirou.yaml").exists()
    assert not (tmp_path / "index/stories/fixture-story.db").exists()
    journal = yaml.safe_load((root / f"failure-{failure_after}/transaction-journal.yaml").read_text(encoding="utf-8"))
    assert journal["status"] == "ROLLED_BACK"


def test_transaction_reconciles_committed_retry_without_duplicate_publication(tmp_path):
    _, _, _, plan, approval, root = ready_plan(tmp_path)
    transaction_root = root / "idempotent"
    first = publish(tmp_path, tmp_path / "index", plan, approval, transaction_root=transaction_root)
    target = tmp_path / "stories/fixture-story/reference/characters/reference-character-shirou.yaml"
    first_hash = hashlib.sha256(target.read_bytes()).hexdigest()
    second = publish(tmp_path, tmp_path / "index", plan, approval, transaction_root=transaction_root)
    assert second["transaction_id"] == first["transaction_id"]
    assert hashlib.sha256(target.read_bytes()).hexdigest() == first_hash
    assert not (target.parent / "deprecated").exists()


def test_tampered_plan_is_rejected_even_if_claimed_hash_is_unchanged(tmp_path):
    _, _, _, plan, _, _ = ready_plan(tmp_path)
    plan["documents"][0]["normalized_document"]["knowledge"]["content"] = "tampered"
    docs = [{
        "proposal_document_id": plan["documents"][0]["proposal_document_id"],
        "normalized_document_sha256": plan["documents"][0]["normalized_document_sha256"],
    }]
    with pytest.raises(KnowledgeError) as error:
        build_exact_approval(plan, approved_plan_sha256=plan["import_plan_sha256"], documents=docs)
    assert error.value.code == "KNOWLEDGE_PLAN_TAMPERED"


def test_middleware_projects_core_capabilities_and_hides_paths(tmp_path):
    initialize_library(tmp_path, stories=("fixture-story",))
    app = KnowledgeApplicationService(tmp_path, tmp_path / "index")
    scope = app.scope_guard.resolve(LogicalScopeRequest("story", "fixture-story", "main"))
    raw = app.commands.create_upload(
        command_id="upload-middleware", scope_kind="story", story_id="fixture-story",
        timeline_id="main", filename="notes.txt", media_type="text/plain", content=b"notes",
    )
    view = app.queries.get_import_snapshot(raw["import_id"], scope)
    assert [action["command"] for action in view["actions"]] == raw["capabilities"]
    serialized = yaml.safe_dump(view, allow_unicode=True)
    assert str(tmp_path) not in serialized
    assert "source_file" not in serialized


def test_retrieval_query_returns_scope_bound_evidence_and_rejects_empty_query(tmp_path):
    from novel_rag.documents import RagDocument

    initialize_library(tmp_path, stories=("fixture-story",))
    document = RagDocument(
        tmp_path / "retrieval.yaml",
        {
            "document_id": "retrieval-v1", "story_id": "fixture-story", "timeline_id": "main",
            "document_type": "reference", "title": "Retrieval", "status": "active", "version": "1.0",
        },
        {"knowledge": {"content": "RETRIEVAL_SENTINEL"}},
    )
    rebuild_scope_index_atomically(tmp_path / "index", [document], story_id="fixture-story")
    app = KnowledgeApplicationService(tmp_path, tmp_path / "index")
    scope = app.scope_guard.resolve(LogicalScopeRequest("story", "fixture-story", "main"))
    result = app.queries.test_retrieval("RETRIEVAL_SENTINEL", scope)
    assert result["scope"] == scope.as_dict()
    assert result["results"][0]["document_id"] == "retrieval-v1"
    assert "source_file" not in yaml.safe_dump(result, allow_unicode=True)
    with pytest.raises(KnowledgeError) as error:
        app.queries.test_retrieval("  ", scope)
    assert error.value.code == "KNOWLEDGE_QUERY_REQUIRED"


def test_shared_scope_requires_explicit_capability(tmp_path):
    initialize_library(tmp_path, stories=("fixture-story",))
    app = KnowledgeApplicationService(tmp_path, tmp_path / "index")
    with pytest.raises(KnowledgeError) as error:
        app.scope_guard.resolve(LogicalScopeRequest("shared", "__shared__", "global"))
    assert error.value.code == "KNOWLEDGE_IMPORT_NOT_ALLOWED"


def test_same_key_requires_explicit_new_version_then_archives_old(tmp_path):
    service, scope, snapshot = staged_service(tmp_path)
    first_proposal = proposal(snapshot["import_id"], snapshot["source_upload_sha256"])
    service.update_proposal(snapshot["import_id"], first_proposal, command_id="proposal-1", scope=scope)
    ready = service.validate_proposal(snapshot["import_id"], command_id="validate-1", scope=scope)
    first_plan = service.get_artifact(snapshot["import_id"], "resolved-plan", scope=scope)
    first_docs = [{"proposal_document_id": row["proposal_document_id"], "normalized_document_sha256": row["normalized_document_sha256"]} for row in first_plan["documents"]]
    service.confirm_reference_import(
        snapshot["import_id"], command_id="publish-1", scope=scope,
        expected_snapshot_token=ready["snapshot_token"], approved_plan_sha256=ready["plan_sha256"], documents=first_docs,
    )

    second = service.create_upload(
        command_id="upload-2", scope_kind="story", story_id="fixture-story", timeline_id="main",
        filename="notes-2.md", media_type="text/markdown", content="第二版".encode(),
    )
    changed = proposal(second["import_id"], second["source_upload_sha256"], "REF_SENTINEL 第二版")
    service.update_proposal(second["import_id"], changed, command_id="proposal-2", scope=scope)
    second_ready = service.validate_proposal(second["import_id"], command_id="validate-2", scope=scope)
    blocked_plan = service.get_artifact(second["import_id"], "resolved-plan", scope=scope)
    assert blocked_plan["documents"][0]["duplicate_status"] == "SAME_DOCUMENT_KEY"
    assert blocked_plan["structural_conflicts"][0]["kind"] == "version_intention_required"

    changed["documents"][0]["version_intention"] = "new_version"
    service.update_proposal(second["import_id"], changed, command_id="proposal-3", scope=scope)
    second_ready = service.validate_proposal(second["import_id"], command_id="validate-3", scope=scope)
    updated_plan = service.get_artifact(second["import_id"], "resolved-plan", scope=scope)
    assert updated_plan["documents"][0]["duplicate_status"] == "NEW_VERSION_REQUIRED"
    docs = [{"proposal_document_id": row["proposal_document_id"], "normalized_document_sha256": row["normalized_document_sha256"]} for row in updated_plan["documents"]]
    result = service.confirm_reference_import(
        second["import_id"], command_id="publish-2", scope=scope,
        expected_snapshot_token=second_ready["snapshot_token"], approved_plan_sha256=second_ready["plan_sha256"], documents=docs,
    )
    assert result["state"] == "VERIFIED"
    active = yaml.safe_load((tmp_path / "stories/fixture-story/reference/characters/reference-character-shirou.yaml").read_text(encoding="utf-8"))
    archived = yaml.safe_load((tmp_path / "stories/fixture-story/reference/characters/deprecated/reference-character-shirou-v1.0.yaml").read_text(encoding="utf-8"))
    assert active["metadata"]["version"] == "1.1"
    assert archived["metadata"]["status"] == "deprecated"
    assert active["metadata"]["supersedes"] == archived["metadata"]["document_id"]


def test_direct_canon_publish_uses_same_exact_transaction(tmp_path):
    service, scope, snapshot = staged_service(tmp_path)
    value = proposal(snapshot["import_id"], snapshot["source_upload_sha256"], "CANON_SENTINEL 正式设定")
    value["documents"][0]["knowledge_kind"] = "canon_change"
    value["documents"][0]["proposed_document_type"] = "canon"
    value["documents"][0]["document_key_intention"] = "canon-character-shirou-new"
    value["documents"][0]["retrieval_queries"] = ["CANON_SENTINEL"]
    service.update_proposal(snapshot["import_id"], value, command_id="proposal-canon", scope=scope)
    ready = service.validate_proposal(snapshot["import_id"], command_id="validate-canon", scope=scope)
    plan = service.get_artifact(snapshot["import_id"], "resolved-plan", scope=scope)
    docs = [{"proposal_document_id": row["proposal_document_id"], "normalized_document_sha256": row["normalized_document_sha256"]} for row in plan["documents"]]
    result = service.approve_knowledge_publish(
        snapshot["import_id"], command_id="publish-canon", scope=scope,
        expected_snapshot_token=ready["snapshot_token"], approved_plan_sha256=ready["plan_sha256"], documents=docs,
    )
    assert result["state"] == "VERIFIED"
    target = tmp_path / "stories/fixture-story/canon/characters/canon-character-shirou-new.yaml"
    assert yaml.safe_load(target.read_text(encoding="utf-8"))["metadata"]["status"] == "canon"


def test_canon_results_have_higher_authority_than_reference(tmp_path):
    from novel_rag.documents import RagDocument

    docs = [
        RagDocument(tmp_path / "reference.yaml", {"document_id": "reference-v1", "story_id": "fixture-story", "timeline_id": "main", "document_type": "reference", "title": "参考", "status": "active", "version": "1.0"}, {"content": "AUTHORITY_SENTINEL"}),
        RagDocument(tmp_path / "canon.yaml", {"document_id": "canon-v1", "story_id": "fixture-story", "timeline_id": "main", "document_type": "canon", "title": "正式", "status": "canon", "version": "1.0"}, {"content": "AUTHORITY_SENTINEL"}),
    ]
    rebuild_scope_index_atomically(tmp_path / "index", docs, story_id="fixture-story")
    results = search_isolated(tmp_path / "index", "AUTHORITY_SENTINEL", "fixture-story", "main", include_shared=False)
    assert [row.document_type for row in results] == ["canon", "reference"]


def test_verification_exception_rolls_back_committed_publish(tmp_path, monkeypatch):
    service, scope, snapshot = staged_service(tmp_path)
    value = proposal(snapshot["import_id"], snapshot["source_upload_sha256"])
    service.update_proposal(snapshot["import_id"], value, command_id="proposal-1", scope=scope)
    ready = service.validate_proposal(snapshot["import_id"], command_id="validate-1", scope=scope)
    plan = service.get_artifact(snapshot["import_id"], "resolved-plan", scope=scope)
    docs = [{"proposal_document_id": row["proposal_document_id"], "normalized_document_sha256": row["normalized_document_sha256"]} for row in plan["documents"]]

    def fail_verification(*args, **kwargs):
        raise RuntimeError("verification infrastructure failed")

    monkeypatch.setattr("novel_rag.knowledge.service.verify_publish", fail_verification)
    with pytest.raises(KnowledgeError) as error:
        service.approve_knowledge_publish(
            snapshot["import_id"], command_id="publish-verification-crash", scope=scope,
            expected_snapshot_token=ready["snapshot_token"], approved_plan_sha256=ready["plan_sha256"], documents=docs,
        )
    assert error.value.code == "KNOWLEDGE_VERIFICATION_FAILED"
    assert not (tmp_path / "stories/fixture-story/reference/characters/reference-character-shirou.yaml").exists()
    failed = service.get_import_snapshot(snapshot["import_id"], scope=scope)
    assert failed["production_effect"] == "rollback_verified"


def test_response_loss_after_commit_reconciles_same_command(tmp_path, monkeypatch):
    service, scope, snapshot = staged_service(tmp_path)
    value = proposal(snapshot["import_id"], snapshot["source_upload_sha256"])
    service.update_proposal(snapshot["import_id"], value, command_id="proposal-1", scope=scope)
    ready = service.validate_proposal(snapshot["import_id"], command_id="validate-1", scope=scope)
    plan = service.get_artifact(snapshot["import_id"], "resolved-plan", scope=scope)
    docs = [{"proposal_document_id": row["proposal_document_id"], "normalized_document_sha256": row["normalized_document_sha256"]} for row in plan["documents"]]
    original = service._save_command
    calls = 0

    def lose_response(*args, **kwargs):
        nonlocal calls
        calls += 1
        raise RuntimeError("response lost")

    monkeypatch.setattr(service, "_save_command", lose_response)
    with pytest.raises(RuntimeError, match="response lost"):
        service.confirm_reference_import(
            snapshot["import_id"], command_id="publish-response-loss", scope=scope,
            expected_snapshot_token=ready["snapshot_token"], approved_plan_sha256=ready["plan_sha256"], documents=docs,
        )
    assert service.get_import_snapshot(snapshot["import_id"], scope=scope)["state"] == "VERIFIED"
    monkeypatch.setattr(service, "_save_command", original)
    reconciled = service.confirm_reference_import(
        snapshot["import_id"], command_id="publish-response-loss", scope=scope,
        expected_snapshot_token=ready["snapshot_token"], approved_plan_sha256=ready["plan_sha256"], documents=docs,
    )
    assert reconciled["state"] == "VERIFIED"
    assert calls == 1


def test_authorized_shared_rule_import_is_reachable_and_isolated(tmp_path):
    initialize_library(tmp_path, stories=("fixture-story",))
    service = KnowledgeService(tmp_path, tmp_path / "index", capabilities=[SHARED_IMPORT_CAPABILITY])
    snapshot = service.create_upload(
        command_id="shared-upload", scope_kind="shared", story_id="__shared__", timeline_id="global",
        filename="rule.yaml", media_type="application/yaml", content=b"rule: shared",
    )
    scope = KnowledgeScope("shared", "__shared__", "global")
    value = {
        "documents": [{
            "proposal_document_id": "shared-rule-import",
            "title": "共享导入规则",
            "knowledge_kind": "writing_rule",
            "proposed_document_type": "rule",
            "entity": "world",
            "metadata": {"module_type": "ruler", "priority": "mandatory", "enforcement": "hard"},
            "normalized_content": {"rule": {"purpose": "SHARED_SENTINEL"}},
            "document_key_intention": "shared-rule-import",
            "retrieval_queries": ["SHARED_SENTINEL"],
            "included": True,
        }],
    }
    service.update_proposal(snapshot["import_id"], value, command_id="shared-proposal", scope=scope)
    ready = service.validate_proposal(snapshot["import_id"], command_id="shared-validate", scope=scope)
    plan = service.get_artifact(snapshot["import_id"], "resolved-plan", scope=scope)
    assert plan["structural_conflicts"] == []
    docs = [{"proposal_document_id": row["proposal_document_id"], "normalized_document_sha256": row["normalized_document_sha256"]} for row in plan["documents"]]
    result = service.approve_knowledge_publish(
        snapshot["import_id"], command_id="shared-publish", scope=scope,
        expected_snapshot_token=ready["snapshot_token"], approved_plan_sha256=ready["plan_sha256"], documents=docs,
    )
    assert result["state"] == "VERIFIED"
    assert (tmp_path / "shared/rules/active/shared-rule-import.yaml").is_file()
    assert (tmp_path / "index/shared.db").is_file()
    assert not (tmp_path / "index/stories/fixture-story.db").exists()


@pytest.mark.parametrize(
    ("filename", "media_type", "content", "code"),
    [
        ("binary.bin", "application/octet-stream", b"data", "KNOWLEDGE_UPLOAD_UNSUPPORTED_FORMAT"),
        ("invalid.txt", "text/plain", b"\xff\xfe", "KNOWLEDGE_UPLOAD_INVALID_ENCODING"),
        ("broken.yaml", "application/yaml", b"key: [", "KNOWLEDGE_UPLOAD_CORRUPT_DOCUMENT"),
    ],
)
def test_upload_rejects_unsupported_invalid_or_corrupt_source(tmp_path, filename, media_type, content, code):
    initialize_library(tmp_path, stories=("fixture-story",))
    service = KnowledgeService(tmp_path, tmp_path / "index")
    with pytest.raises(KnowledgeError) as error:
        service.create_upload(
            command_id=f"upload-{code}", scope_kind="story", story_id="fixture-story", timeline_id="main",
            filename=filename, media_type=media_type, content=content,
        )
    assert error.value.code == code


def test_scope_rejects_unknown_timeline_and_cross_story_identity(tmp_path):
    initialize_library(tmp_path)
    service = KnowledgeService(tmp_path, tmp_path / "index")
    with pytest.raises(KnowledgeError) as error:
        service.create_upload(
            command_id="bad-timeline", scope_kind="story", story_id="fixture-story", timeline_id="other-main",
            filename="notes.txt", media_type="text/plain", content=b"notes",
        )
    assert error.value.code == "KNOWLEDGE_SCOPE_INVALID"


def test_batch_proposal_binds_and_publishes_every_included_document(tmp_path):
    service, scope, snapshot = staged_service(tmp_path)
    value = proposal(snapshot["import_id"], snapshot["source_upload_sha256"])
    second = dict(value["documents"][0])
    second.update({
        "proposal_document_id": "rin-reference",
        "title": "凛参考资料",
        "normalized_content": "RIN_SENTINEL 参考事实",
        "document_key_intention": "reference-character-rin",
        "retrieval_queries": ["RIN_SENTINEL"],
    })
    value["documents"].append(second)
    service.update_proposal(snapshot["import_id"], value, command_id="batch-proposal", scope=scope)
    ready = service.validate_proposal(snapshot["import_id"], command_id="batch-validate", scope=scope)
    plan = service.get_artifact(snapshot["import_id"], "resolved-plan", scope=scope)
    assert len(plan["documents"]) == 2
    docs = [{"proposal_document_id": row["proposal_document_id"], "normalized_document_sha256": row["normalized_document_sha256"]} for row in plan["documents"]]
    result = service.confirm_reference_import(
        snapshot["import_id"], command_id="batch-publish", scope=scope,
        expected_snapshot_token=ready["snapshot_token"], approved_plan_sha256=ready["plan_sha256"], documents=docs,
    )
    assert result["state"] == "VERIFIED"
    assert (tmp_path / "stories/fixture-story/reference/characters/reference-character-shirou.yaml").is_file()
    assert (tmp_path / "stories/fixture-story/reference/characters/reference-character-rin.yaml").is_file()


def test_reference_plan_projects_both_confirmation_actions(tmp_path):
    service, scope, snapshot = staged_service(tmp_path)
    value = proposal(snapshot["import_id"], snapshot["source_upload_sha256"])
    service.update_proposal(snapshot["import_id"], value, command_id="proposal-1", scope=scope)
    ready = service.validate_proposal(snapshot["import_id"], command_id="validate-1", scope=scope)
    assert ready["capabilities"] == [
        "update_proposal", "split_proposal_document",
        "confirm_reference_import", "approve_knowledge_publish", "cancel_import",
    ]


def test_canon_plan_projects_only_approve_confirmation_action(tmp_path):
    service, scope, snapshot = staged_service(tmp_path)
    value = proposal(snapshot["import_id"], snapshot["source_upload_sha256"])
    value["documents"][0].update({
        "knowledge_kind": "canon_change",
        "proposed_document_type": "canon",
        "title": "canon change",
        "normalized_content": "CANON_SENTINEL canon change",
        "document_key_intention": "canon-style-sample",
    })
    service.update_proposal(snapshot["import_id"], value, command_id="proposal-canon", scope=scope)
    ready = service.validate_proposal(snapshot["import_id"], command_id="validate-canon", scope=scope)
    assert ready["capabilities"] == [
        "update_proposal", "split_proposal_document", "approve_knowledge_publish", "cancel_import",
    ]
    plan = service.get_artifact(snapshot["import_id"], "resolved-plan", scope=scope)
    documents = [{
        "proposal_document_id": row["proposal_document_id"],
        "normalized_document_sha256": row["normalized_document_sha256"],
    } for row in plan["documents"]]
    with pytest.raises(KnowledgeError) as error:
        service.confirm_reference_import(
            snapshot["import_id"], command_id="confirm-invalid", scope=scope,
            expected_snapshot_token=ready["snapshot_token"],
            approved_plan_sha256=ready["plan_sha256"], documents=documents,
        )
    assert error.value.code == "KNOWLEDGE_CONFIRMATION_INVALID"


def test_mixed_plan_projects_only_approve_and_edit_clears_projection(tmp_path):
    service, scope, snapshot = staged_service(tmp_path)
    value = proposal(snapshot["import_id"], snapshot["source_upload_sha256"])
    value["documents"].append(dict(value["documents"][0], **{
        "proposal_document_id": "canon-extra",
        "knowledge_kind": "canon_change",
        "proposed_document_type": "canon",
        "title": "canon extra",
        "document_key_intention": "canon-extra",
        "normalized_content": "CANON_SENTINEL canon extra",
    }))
    service.update_proposal(snapshot["import_id"], value, command_id="proposal-mixed", scope=scope)
    ready = service.validate_proposal(snapshot["import_id"], command_id="validate-mixed", scope=scope)
    assert "confirm_reference_import" not in ready["capabilities"]
    assert "approve_knowledge_publish" in ready["capabilities"]

    editable_keys = {
        "proposal_document_id", "title", "knowledge_kind", "entity", "normalized_content",
        "document_key_intention", "version_intention", "retrieval_queries", "included",
    }
    edited = {
        "documents": [{key: row[key] for key in editable_keys if key in row} for row in value["documents"]]
    }
    edited["documents"][0]["title"] = "edited title"
    service.update_proposal(
        snapshot["import_id"], edited, command_id="proposal-edit", scope=scope,
        expected_snapshot_token=ready["snapshot_token"],
    )
    snapshot_view = service.get_import_snapshot(snapshot["import_id"], scope=scope)
    assert snapshot_view["state"] == "PROPOSAL_READY"
    assert "confirm_reference_import" not in snapshot_view["capabilities"]
    assert "approve_knowledge_publish" not in snapshot_view["capabilities"]

def test_schema_structural_conflict_carries_readable_message(tmp_path):
    """A schema-level structural conflict must tell the user which document and which fields are wrong."""
    service, scope, snapshot = staged_service(tmp_path)
    rule_proposal = {
        "import_id": snapshot["import_id"],
        "source_upload_sha256": snapshot["source_upload_sha256"],
        "documents": [{
            "proposal_document_id": "style-rule-1",
            "title": "文风规则一",
            "knowledge_kind": "writing_rule",
            "proposed_document_type": "rule",
            "entity": "world",
            "metadata": {},
            "normalized_content": "叙述原则，不复制具体句子",
            "document_key_intention": "rule-style-1",
            "semantic_conflict_advisories": [],
            "retrieval_queries": ["STYLE_SENTINEL"],
            "included": True,
        }],
    }
    service.update_proposal(snapshot["import_id"], rule_proposal, command_id="proposal-1", scope=scope)
    service.validate_proposal(snapshot["import_id"], command_id="validate-1", scope=scope)
    plan = service.get_artifact(snapshot["import_id"], "resolved-plan", scope=scope)
    conflicts = plan["structural_conflicts"]
    assert conflicts, "rule without module metadata must produce structural conflicts"
    first = conflicts[0]
    assert first["kind"] == "schema"
    assert first["proposal_document_id"] == "style-rule-1"
    assert "metadata.module_type" in first["message"]
    assert first["proposal_document_id"] in first["message"]
    for key in ("module_type", "priority", "enforcement"):
        assert any(f"metadata.{key}" in item.get("message", "") for item in conflicts)

def test_approve_blocked_by_structural_conflict_reports_conflict_details(tmp_path):
    """The approve failure must carry the concrete conflict list so the GUI can surface it."""
    service, scope, snapshot = staged_service(tmp_path)
    rule_proposal = {
        "import_id": snapshot["import_id"],
        "source_upload_sha256": snapshot["source_upload_sha256"],
        "documents": [{
            "proposal_document_id": "style-rule-2",
            "title": "文风规则二",
            "knowledge_kind": "writing_rule",
            "proposed_document_type": "rule",
            "entity": "world",
            "metadata": {},
            "normalized_content": "不展示规则本身",
            "document_key_intention": "rule-style-2",
            "semantic_conflict_advisories": [],
            "retrieval_queries": ["STYLE_SENTINEL"],
            "included": True,
        }],
    }
    service.update_proposal(snapshot["import_id"], rule_proposal, command_id="proposal-2", scope=scope)
    ready = service.validate_proposal(snapshot["import_id"], command_id="validate-2", scope=scope)
    assert ready["state"] == "READY_FOR_CONFIRMATION"
    with pytest.raises(KnowledgeError) as error:
        service.approve_knowledge_publish(
            snapshot["import_id"], command_id="approve-1", scope=scope,
            expected_snapshot_token=ready["snapshot_token"],
            approved_plan_sha256=ready["plan_sha256"],
            documents=[{"proposal_document_id": "style-rule-2", "normalized_document_sha256": ""}],
        )
    assert error.value.code == "KNOWLEDGE_STRUCTURAL_CONFLICT"
    conflicts = (error.value.details or {}).get("structural_conflicts", [])
    assert conflicts and conflicts[0]["proposal_document_id"] == "style-rule-2"
    assert "metadata.module_type" in conflicts[0].get("message", "")

def _rule_proposal(snapshot: dict, proposal_id: str, title: str, key: str) -> dict:
    return {
        "import_id": snapshot["import_id"],
        "source_upload_sha256": snapshot["source_upload_sha256"],
        "documents": [{
            "proposal_document_id": proposal_id,
            "title": title,
            "knowledge_kind": "writing_rule",
            "proposed_document_type": "rule",
            "entity": "world",
            "metadata": {},
            "normalized_content": "叙述原则",
            "document_key_intention": key,
            "semantic_conflict_advisories": [],
            "retrieval_queries": ["STYLE_SENTINEL"],
            "included": True,
        }],
    }


def test_structural_conflicts_are_marked_repairable_with_authoritative_defaults(tmp_path):
    service, scope, snapshot = staged_service(tmp_path)
    service.update_proposal(snapshot["import_id"], _rule_proposal(snapshot, "style-rule-1", "文风规则一", "rule-style-1"), command_id="proposal-1", scope=scope)
    service.validate_proposal(snapshot["import_id"], command_id="validate-1", scope=scope)
    plan = service.get_artifact(snapshot["import_id"], "resolved-plan", scope=scope)
    conflict = plan["structural_conflicts"][0]
    assert conflict["kind"] == "schema"
    assert conflict["repairable"] is True
    assert conflict["repair"]["kind"] == "fill_module_metadata"
    assert conflict["repair"]["fields"]["module_type"] == "ruler"
    assert conflict["repair"]["fields"]["priority"] == "global"
    assert conflict["repair"]["fields"]["enforcement"] == "mandatory"


def test_repair_fills_missing_metadata_then_revalidation_passes(tmp_path):
    service, scope, snapshot = staged_service(tmp_path)
    service.update_proposal(snapshot["import_id"], _rule_proposal(snapshot, "style-rule-2", "文风规则二", "rule-style-2"), command_id="proposal-1", scope=scope)
    ready = service.validate_proposal(snapshot["import_id"], command_id="validate-1", scope=scope)
    assert ready["state"] == "READY_FOR_CONFIRMATION"
    assert service.get_artifact(snapshot["import_id"], "resolved-plan", scope=scope)["structural_conflicts"]

    repaired = service.repair_structural_conflicts(snapshot["import_id"], command_id="repair-1", scope=scope)
    assert repaired["state"] == "PROPOSAL_READY"
    assert repaired["proposal_sha256"]

    again = service.validate_proposal(snapshot["import_id"], command_id="validate-2", scope=scope)
    assert again["state"] == "READY_FOR_CONFIRMATION"
    plan = service.get_artifact(snapshot["import_id"], "resolved-plan", scope=scope)
    assert plan["structural_conflicts"] == []
    document = service.get_artifact(snapshot["import_id"], "proposal", scope=scope)["documents"][0]
    assert document["metadata"]["module_type"] == "ruler"
    assert document["metadata"]["priority"] == "global"
    assert document["metadata"]["enforcement"] == "mandatory"


def test_repair_is_idempotent_and_rejects_no_repairable_conflicts(tmp_path):
    service, scope, snapshot = staged_service(tmp_path)
    service.update_proposal(snapshot["import_id"], _rule_proposal(snapshot, "style-rule-3", "文风规则三", "rule-style-3"), command_id="proposal-1", scope=scope)
    service.validate_proposal(snapshot["import_id"], command_id="validate-1", scope=scope)
    first = service.repair_structural_conflicts(snapshot["import_id"], command_id="repair-1", scope=scope)
    second = service.repair_structural_conflicts(snapshot["import_id"], command_id="repair-1", scope=scope)
    assert first == second
    with pytest.raises(KnowledgeError) as error:
        service.repair_structural_conflicts(snapshot["import_id"], command_id="repair-2", scope=scope)
    assert error.value.code == "KNOWLEDGE_NO_REPAIRABLE_CONFLICT"


def test_repair_fills_missing_module_metadata_even_when_other_errors_remain(tmp_path):
    service, scope, snapshot = staged_service(tmp_path)
    proposal = _rule_proposal(snapshot, "style-rule-4", "文风规则四", "rule-style-4")
    proposal["documents"][0]["metadata"] = {"module_type": "bogus"}
    service.update_proposal(snapshot["import_id"], proposal, command_id="proposal-1", scope=scope)
    service.validate_proposal(snapshot["import_id"], command_id="validate-1", scope=scope)
    plan = service.get_artifact(snapshot["import_id"], "resolved-plan", scope=scope)
    conflict = plan["structural_conflicts"][0]
    assert conflict["proposal_document_id"] == "style-rule-4"
    assert conflict["repairable"] is True
    assert conflict["repair"]["kind"] == "fill_module_metadata"

    repaired = service.repair_structural_conflicts(snapshot["import_id"], command_id="repair-1", scope=scope)
    assert repaired["state"] == "PROPOSAL_READY"
    document = service.get_artifact(snapshot["import_id"], "proposal", scope=scope)["documents"][0]
    assert document["metadata"]["module_type"] == "bogus"
    assert document["metadata"]["priority"] == "global"
    assert document["metadata"]["enforcement"] == "mandatory"

    again = service.validate_proposal(snapshot["import_id"], command_id="validate-2", scope=scope)
    assert again["state"] == "READY_FOR_CONFIRMATION"
    plan = service.get_artifact(snapshot["import_id"], "resolved-plan", scope=scope)
    remaining = [item for item in plan["structural_conflicts"] if item["proposal_document_id"] == "style-rule-4"]
    assert remaining
    assert remaining[0]["repairable"] is False
    assert any("module_type" in error for error in remaining[0]["errors"])
