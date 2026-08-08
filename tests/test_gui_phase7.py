from pathlib import Path

import yaml

from novel_rag.documents import load_document
from novel_rag.index import SqliteIndex
from novel_rag.knowledge import KnowledgeScope, KnowledgeService
from novel_rag.knowledge_middleware.queries import KnowledgeQueries
from novel_rag.scaffold import create_story


def _write(path: Path, metadata: dict, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump({"metadata": metadata, "knowledge": {"content": content}}, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def _initialize_library(root: Path) -> None:
    for path, value in (
        (root / "registry/layout.yaml", {"layout_version": "2.0"}),
        (root / "registry/stories.yaml", {"stories": []}),
        (root / "shared/registry/module-defaults.yaml", {"modules": []}),
        (root / "shared/registry/version-map.yaml", {"versions": []}),
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(value, allow_unicode=True, sort_keys=False), encoding="utf-8")
    create_story(root, story_id="story-a", title="Story A")


def test_formal_library_detail_projects_version_history_and_readonly_retrieval_evidence(tmp_path):
    _initialize_library(tmp_path)
    base = {
        "story_id": "story-a", "timeline_id": "main", "document_type": "canon",
        "document_key": "canon-character-mira", "title": "米拉人物设定", "entity": "character",
        "source": "knowledge_import", "updated_at": "2026-08-01",
    }
    old_path = tmp_path / "stories/story-a/canon/characters/deprecated/canon-character-mira-v1.0.yaml"
    current_path = tmp_path / "stories/story-a/canon/characters/canon-character-mira.yaml"
    _write(old_path, {**base, "document_id": "mira-v1.0", "version": "1.0", "status": "deprecated", "supersedes": []}, "旧版本")
    _write(current_path, {**base, "document_id": "mira-v2.0", "version": "2.0", "status": "canon", "supersedes": "mira-v1.0"}, "当前正式设定")
    runtime_proposal = tmp_path / "stories/story-a/runtime/knowledge-imports/import-a/proposal.yaml"
    _write(runtime_proposal, {**base, "document_id": "proposal-a", "version": "3.0", "status": "draft"}, "未批准")
    index_root = tmp_path / "index"
    SqliteIndex(index_root / "stories/story-a.db").rebuild([load_document(old_path), load_document(current_path)])

    queries = KnowledgeQueries(KnowledgeService(tmp_path, index_root))
    scope = KnowledgeScope("story", "story-a", "main")
    library = queries.get_document_library(scope)
    assert {row["document_id"] for row in library} == {"mira-v1.0", "mira-v2.0"}
    assert "proposal-a" not in {row["document_id"] for row in library}

    detail = queries.get_document_detail(scope, "mira-v2.0")
    assert detail["content"] == "当前正式设定"
    assert detail["supersedes"] == ["mira-v1.0"]
    assert [row["document_id"] for row in detail["version_history"]] == ["mira-v2.0", "mira-v1.0"]
    assert detail["retrieval_evidence"] == {
        "indexed": True, "scope_verified": True, "searchable": True, "status": "canon",
    }
    assert not any("path" in key or "database" in key for key in detail["retrieval_evidence"])
