from pathlib import Path

import pytest
import yaml

from novel_rag.documents import RagDocument, validate_document
from novel_rag.index import SqliteIndex
from novel_rag.layout import outline_document_path
from novel_rag.outline import validate_outline_documents, validate_outline_version_relations
from novel_rag.scaffold import create_story


def write_yaml(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(value, allow_unicode=True, sort_keys=False), encoding="utf-8")


def initialize_library(root: Path, stories=("fixture-story",)) -> None:
    write_yaml(root / "registry" / "layout.yaml", {"layout_version": "2.0"})
    write_yaml(root / "registry" / "stories.yaml", {"stories": []})
    write_yaml(root / "shared" / "registry" / "module-defaults.yaml", {"modules": []})
    write_yaml(root / "shared" / "registry" / "version-map.yaml", {"versions": []})
    for story in stories:
        create_story(root, story_id=story, title=story)


def outline_body() -> dict:
    return {
        "summary": "测试",
        "opening_state": "",
        "goals": [], "must_happen": [], "must_preserve": [], "should_happen": [],
        "may_happen": [], "must_not_happen": [], "required_events": [], "required_order": [],
        "required_dialogue": [], "required_images": [], "required_reveals": [],
        "forbidden_reveals": [], "character_changes": [], "relationship_changes": [],
        "required_result": "", "ending_state": "", "future_hooks": [], "nodes": [], "overrides": [],
    }


def document(level: str, *, volume=None, chapter=None, scene=None, status="active") -> RagDocument:
    metadata = {
        "document_id": f"outline-{level}-v1.0",
        "document_key": f"fixture-story|main|{level}|{volume or ''}|{chapter or ''}|{scene or ''}|main",
        "story_id": "fixture-story", "timeline_id": "main", "document_type": "outline",
        "outline_level": level, "outline_id": "main", "title": "测试",
        "volume": volume, "chapter": chapter, "scene": scene,
        "version": "1.0", "status": status, "source_hash": "abc",
    }
    return RagDocument(Path("outline.yaml"), metadata, {"outline": outline_body()})


@pytest.mark.parametrize(
    ("level", "volume", "chapter", "scene"),
    (("series", None, None, None), ("volume", 4, None, None),
     ("chapter", 4, 18, None), ("scene", 4, 18, 2)),
)
def test_four_outline_coordinate_shapes_are_valid(level, volume, chapter, scene):
    assert validate_document(document(level, volume=volume, chapter=chapter, scene=scene)) == []


@pytest.mark.parametrize(
    "value",
    (document("series", volume=4), document("volume"), document("volume", volume=4, chapter=1),
     document("chapter", volume=4), document("chapter", volume=4, chapter=18, scene=2),
     document("scene", volume=4, chapter=18)),
)
def test_illegal_coordinate_combinations_are_rejected(value):
    assert validate_document(value)


def test_runtime_contract_cannot_be_imported_as_outline():
    value = document("series")
    value = RagDocument(value.path, value.metadata, {
        "outline": outline_body(), "resolved_outline_contract": {"identity": {}}
    })
    assert any("runtime" in error for error in validate_document(value))


def test_story_and_timeline_must_be_registered(tmp_path):
    initialize_library(tmp_path)
    value = document("series")
    raw = {"metadata": {**value.metadata, "story_id": "missing"}, "outline": outline_body()}
    errors = validate_outline_documents(tmp_path, [raw])
    assert any("未注册 story_id" in error for error in errors)
    raw["metadata"]["story_id"] = "fixture-story"
    raw["metadata"]["timeline_id"] = "alternate"
    errors = validate_outline_documents(tmp_path, [raw])
    assert any("未注册 timeline_id" in error for error in errors)


def test_layout_produces_unique_canonical_paths(tmp_path):
    assert outline_document_path(tmp_path, "fixture-story", "series") == tmp_path / "stories/fixture-story/outline/series/main.yaml"
    assert outline_document_path(tmp_path, "fixture-story", "volume", volume=4) == tmp_path / "stories/fixture-story/outline/volumes/volume-04.yaml"
    assert outline_document_path(tmp_path, "fixture-story", "chapter", volume=4, chapter=18) == tmp_path / "stories/fixture-story/outline/chapters/volume-04/chapter-018.yaml"
    assert outline_document_path(tmp_path, "fixture-story", "scene", volume=4, chapter=18, scene=2) == tmp_path / "stories/fixture-story/outline/scenes/volume-04/chapter-018/scene-002.yaml"


def test_scaffold_creates_four_outline_levels(tmp_path):
    initialize_library(tmp_path)
    root = tmp_path / "stories" / "fixture-story" / "outline"
    assert all((root / name).is_dir() for name in ("series", "volumes", "chapters", "scenes"))


def test_exact_index_filter_excludes_deprecated(tmp_path):
    index = SqliteIndex(tmp_path / "outline.db")
    active = document("series")
    old = document("series", status="deprecated")
    old = RagDocument(old.path, {**old.metadata, "document_id": "outline-series-v0.9", "version": "0.9"}, old.body)
    index.rebuild([active, old])
    rows = index.filter_documents(
        "fixture-story", "main", document_type="outline",
        metadata_filters={"outline_level": "series"},
    )
    assert [row.document_id for row in rows] == ["outline-series-v1.0"]


def test_active_supersedes_must_point_to_same_key_deprecated_version():
    old = document("series", status="active")
    old = RagDocument(old.path, {**old.metadata, "document_id": "old-v1.0"}, old.body)
    active = document("series")
    active = RagDocument(active.path, {**active.metadata, "document_id": "new-v1.1", "supersedes": "old-v1.0"}, active.body)
    errors = validate_outline_version_relations([old, active])
    assert any("deprecated/archived" in message for _, message in errors)
