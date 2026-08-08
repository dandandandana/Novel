from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from novel_rag.index import SqliteIndex
from novel_rag.outline import (
    OutlineConflictError,
    OutlineError,
    ensure_within_workspace,
    get_outline_stack,
    import_outline_documents,
    normalize_sources,
    write_resolved_contract,
)
from novel_rag.scaffold import create_story


FIXTURES = Path(__file__).parent / "fixtures" / "outline"


def test_document_service_import_does_not_load_outline_workflow():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; import novel_rag.service; "
            "assert 'novel_rag.outline' not in sys.modules; "
            "assert 'novel_rag.outline_validation' in sys.modules",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stderr == ""


def write_yaml(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(value, allow_unicode=True, sort_keys=False), encoding="utf-8")


def initialize_library(root: Path, stories=("fixture-story",)) -> None:
    write_yaml(root / "registry/layout.yaml", {"layout_version": "2.0"})
    write_yaml(root / "registry/stories.yaml", {"stories": []})
    write_yaml(root / "shared/registry/module-defaults.yaml", {"modules": []})
    write_yaml(root / "shared/registry/version-map.yaml", {"versions": []})
    for story in stories:
        create_story(root, story_id=story, title=story)


def snapshot(root: Path) -> dict[str, tuple[int, int, str]]:
    return {
        str(path.relative_to(root)): (
            path.stat().st_size,
            path.stat().st_mtime_ns,
            hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        for path in sorted(root.rglob("*")) if path.is_file()
    }


def chapter_documents(source=FIXTURES / "chapter-natural.txt", **overrides):
    options = dict(
        story_id="fixture-story", timeline_id="main", level="chapter",
        volume=4, chapter=18,
    )
    options.update(overrides)
    source_path = Path(source).resolve()
    repo_root = Path(__file__).resolve().parents[1]
    try:
        source_path.relative_to(repo_root)
    except ValueError:
        workspace_root = source_path.parent
    else:
        workspace_root = repo_root
    return normalize_sources([source_path], workspace_root=workspace_root, **options)


def test_first_import_then_same_content_is_idempotent_without_mtime_change(tmp_path):
    initialize_library(tmp_path)
    documents = chapter_documents()
    first = import_outline_documents(tmp_path, tmp_path / "index", documents)
    target = tmp_path / "stories/fixture-story/outline/chapters/volume-04/chapter-018.yaml"
    first_mtime = target.stat().st_mtime_ns
    first_db_size = (tmp_path / "index/stories/fixture-story.db").stat().st_size
    second = import_outline_documents(tmp_path, tmp_path / "index", documents)
    assert first["outline_import"]["create"] == [str(target)]
    assert second["outline_import"]["unchanged"] == [str(target)]
    assert target.stat().st_mtime_ns == first_mtime
    assert (tmp_path / "index/stories/fixture-story.db").stat().st_size == first_db_size


def test_changed_content_same_key_requires_explicit_update(tmp_path):
    initialize_library(tmp_path)
    source = tmp_path / "chapter.txt"
    source.write_text("章节：\n1. 第一版。", encoding="utf-8")
    import_outline_documents(tmp_path, tmp_path / "index", chapter_documents(source))
    source.write_text("章节：\n1. 第二版。", encoding="utf-8")
    with pytest.raises(OutlineConflictError, match="显式"):
        import_outline_documents(tmp_path, tmp_path / "index", chapter_documents(source))


def test_explicit_replace_archives_old_version_and_only_new_is_active(tmp_path):
    initialize_library(tmp_path)
    source = tmp_path / "chapter.txt"
    source.write_text("章节：\n1. 第一版。", encoding="utf-8")
    import_outline_documents(tmp_path, tmp_path / "index", chapter_documents(source))
    source.write_text("章节：\n1. 第二版。", encoding="utf-8")
    updated = chapter_documents(source)
    import_outline_documents(tmp_path, tmp_path / "index", updated, replace=True)
    active = yaml.safe_load((tmp_path / "stories/fixture-story/outline/chapters/volume-04/chapter-018.yaml").read_text(encoding="utf-8"))
    archived = yaml.safe_load((tmp_path / "stories/fixture-story/outline/chapters/volume-04/deprecated/chapter-018-v1.0.yaml").read_text(encoding="utf-8"))
    assert active["metadata"]["version"] == "1.1"
    assert active["metadata"]["supersedes"] == archived["metadata"]["document_id"]
    assert archived["metadata"]["status"] == "deprecated"
    rows = SqliteIndex(tmp_path / "index/stories/fixture-story.db").filter_documents(
        "fixture-story", "main", document_type="outline",
        metadata_filters={"outline_level": "chapter", "volume": 4, "chapter": 18},
    )
    assert [row.document_id for row in rows] == [active["metadata"]["document_id"]]


def test_explicit_new_version_uses_requested_version_and_archives_old(tmp_path):
    initialize_library(tmp_path)
    source = tmp_path / "chapter.txt"
    source.write_text("1. 初始节点", encoding="utf-8")
    import_outline_documents(tmp_path, tmp_path / "index", chapter_documents(source))

    source.write_text("1. 更新节点", encoding="utf-8")
    report = import_outline_documents(
        tmp_path,
        tmp_path / "index",
        chapter_documents(source),
        new_version="2.5",
    )

    active_path = tmp_path / "stories/fixture-story/outline/chapters/volume-04/chapter-018.yaml"
    archived_path = tmp_path / "stories/fixture-story/outline/chapters/volume-04/deprecated/chapter-018-v1.0.yaml"
    active = yaml.safe_load(active_path.read_text(encoding="utf-8"))
    archived = yaml.safe_load(archived_path.read_text(encoding="utf-8"))
    assert report["outline_import"]["replace"] == [str(active_path)]
    assert active["metadata"]["version"] == "2.5"
    assert active["metadata"]["document_id"].endswith("-v2.5")
    assert archived["metadata"]["status"] == "deprecated"
    assert active["metadata"]["supersedes"] == archived["metadata"]["document_id"]


def test_dry_run_has_zero_file_index_registry_and_mtime_changes(tmp_path):
    initialize_library(tmp_path)
    before = snapshot(tmp_path)
    result = import_outline_documents(
        tmp_path, tmp_path / "index", chapter_documents(), dry_run=True,
    )
    assert result["outline_import"]["create"]
    assert snapshot(tmp_path) == before
    assert not (tmp_path / "index").exists()
    assert not (tmp_path / "stories/fixture-story/outline/chapters/volume-04").exists()


def test_multilevel_import_is_all_or_none_when_one_block_invalid(tmp_path):
    initialize_library(tmp_path)
    before = snapshot(tmp_path)
    with pytest.raises(OutlineError):
        documents = normalize_sources(
            [FIXTURES / "invalid-multi-level.md"], story_id="fixture-story", timeline_id="main"
        )
        import_outline_documents(tmp_path, tmp_path / "index", documents)
    assert snapshot(tmp_path) == before


def test_multilevel_file_imports_four_layers_and_builds_stack(tmp_path):
    initialize_library(tmp_path)
    documents = normalize_sources(
        [FIXTURES / "multi-level.md"], story_id="fixture-story", timeline_id="main"
    )
    result = import_outline_documents(tmp_path, tmp_path / "index", documents)
    assert len(result["outline_import"]["create"]) == 4
    stack = get_outline_stack(
        tmp_path, tmp_path / "index", story_id="fixture-story", timeline_id="main",
        volume=4, chapter=18, scene=2,
    )
    assert [source["outline_level"] for source in stack.sources] == ["series", "volume", "chapter", "scene"]


def test_index_failure_rolls_back_documents_registry_and_database(tmp_path, monkeypatch):
    initialize_library(tmp_path)
    before = snapshot(tmp_path)
    before_directories = {str(path.relative_to(tmp_path)) for path in tmp_path.rglob("*") if path.is_dir()}

    def fail_rebuild(self, documents):
        raise RuntimeError("simulated index failure")

    monkeypatch.setattr(SqliteIndex, "rebuild", fail_rebuild)
    with pytest.raises(RuntimeError, match="simulated"):
        import_outline_documents(tmp_path, tmp_path / "index", chapter_documents())
    assert snapshot(tmp_path) == before
    assert {str(path.relative_to(tmp_path)) for path in tmp_path.rglob("*") if path.is_dir()} == before_directories


def test_import_does_not_touch_history_or_state_and_only_indexes_target_story(tmp_path):
    initialize_library(tmp_path, stories=("fixture-story", "other-story"))
    protected = [
        tmp_path / "stories/fixture-story/history",
        tmp_path / "stories/fixture-story/character-state",
        tmp_path / "stories/fixture-story/world-state",
    ]
    before = {str(root): snapshot(root) for root in protected}
    import_outline_documents(tmp_path, tmp_path / "index", chapter_documents())
    assert {str(root): snapshot(root) for root in protected} == before
    assert (tmp_path / "index/stories/fixture-story.db").exists()
    assert not (tmp_path / "index/stories/other-story.db").exists()
    assert not (tmp_path / "index/shared.db").exists()


def test_workspace_guard_rejects_outside_path():
    outside = Path("C:/Windows")
    with pytest.raises(OutlineError, match="越出工作区"):
        ensure_within_workspace(outside)


def test_resolved_contract_can_only_write_under_story_runtime(tmp_path):
    initialize_library(tmp_path)
    target = write_resolved_contract(
        tmp_path, "fixture-story", Path("current-task/resolved-outline-contract.yaml"),
        {"resolved_outline_contract": {"identity": {"story_id": "fixture-story"}}},
    )
    assert target == tmp_path / "stories/fixture-story/runtime/current-task/resolved-outline-contract.yaml"
    with pytest.raises(OutlineError, match="runtime 输出 越界"):
        write_resolved_contract(
            tmp_path, "fixture-story", tmp_path / "stories/fixture-story/outline/bad.yaml",
            {"resolved_outline_contract": {}},
        )


def test_default_temp_workspace_is_contained_and_external_sources_require_injection(tmp_path):
    source = tmp_path / "chapter.yaml"
    write_yaml(source, {
        "metadata": {
            "story_id": "fixture-story",
            "timeline_id": "main",
            "document_type": "outline",
            "outline_level": "chapter",
            "volume": 4,
            "chapter": 18,
        },
        "outline": {"summary": "temporary workspace"},
    })
    with pytest.raises(OutlineError):
        normalize_sources([source])
    [document] = normalize_sources([source], workspace_root=tmp_path)
    assert document["metadata"]["source_file"].endswith("chapter.yaml")
    with pytest.raises(OutlineError):
        normalize_sources([Path("C:/Windows/win.ini")])
