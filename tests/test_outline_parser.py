from pathlib import Path

import pytest

from novel_rag.outline import OutlineError, normalize_sources as _normalize_sources, parse_outline_source


FIXTURES = Path(__file__).parent / "fixtures" / "outline"


def normalize_sources(sources, **kwargs):
    values = [Path(source) for source in sources]
    workspace_root = kwargs.pop("workspace_root", None)
    if workspace_root is None:
        repo_root = Path(__file__).resolve().parents[1]
        try:
            for source in values:
                source.resolve().relative_to(repo_root)
        except ValueError:
            workspace_root = values[0].resolve().parent
        else:
            workspace_root = repo_root
    return _normalize_sources(values, workspace_root=workspace_root, **kwargs)


def test_series_natural_language_preserves_order_and_endings():
    [document] = normalize_sources(
        [FIXTURES / "series-natural.txt"],
        story_id="fixture-story", timeline_id="main", level="series",
    )
    outline = document["outline"]
    assert outline["summary"].startswith("该同人大概是一个普通人")
    assert [node["title"] for node in outline["nodes"]] == [
        "大纲", "开幕", "特异点F", "伦敦篇", "第一特异点", "第二特异点", "第三特异点", "个人结局"
    ]
    assert "藤丸立香：创造新世界" in outline["nodes"][-1]["content"]
    assert "【故尊复现】" in outline["nodes"][0]["content"]
    assert outline["must_happen"] == []
    assert outline["must_not_happen"] == []


def test_chapter_numbered_nodes_keep_one_through_ten_and_long_content():
    [document] = normalize_sources(
        [FIXTURES / "chapter-natural.txt"], story_id="fixture-story", timeline_id="main",
        level="chapter", volume=4, chapter=18,
    )
    assert document["metadata"]["title"] == "战后修正期"
    nodes = document["outline"]["nodes"]
    assert [node["order"] for node in nodes] == list(range(1, 11))
    assert "（女）" in nodes[8]["content"]
    assert "准备进发下一个特异点" in nodes[9]["content"]
    assert document["outline"]["relationship_changes"] == []


def test_volume_uses_numbered_parser_without_requiring_chapter():
    [document] = normalize_sources(
        [FIXTURES / "volume-natural.md"], story_id="fixture-story", timeline_id="main",
        level="volume", volume=4,
    )
    assert document["metadata"]["title"] == "日本篇"
    assert len(document["outline"]["nodes"]) == 3
    assert "（但暂不公开敌人真名）" in document["outline"]["nodes"][1]["content"]


def test_scene_parser_recognizes_context_and_exit_condition():
    [document] = normalize_sources(
        [FIXTURES / "scene-natural.txt"], story_id="fixture-story", timeline_id="main",
        level="scene", volume=4, chapter=18, scene=2,
    )
    context = document["outline"]["scene_context"]
    assert context == {
        "pov": "藤丸立香", "location": "迦勒底管制室",
        "participants": ["立香", "士郎", "奥尔加玛丽"], "exit_condition": "众人决定休整。",
    }
    assert len(document["outline"]["nodes"]) == 3


def test_explicit_multilevel_file_parses_four_independent_documents():
    documents = normalize_sources(
        [FIXTURES / "multi-level.md"], story_id="fixture-story", timeline_id="main",
    )
    assert [document["metadata"]["outline_level"] for document in documents] == [
        "series", "volume", "chapter", "scene"
    ]
    assert len({document["metadata"]["document_key"] for document in documents}) == 4
    assert documents[0]["outline"]["forbidden_reveals"][0]["content"] == "黑幕的真实姓名"


def test_yaml_multi_document_is_supported():
    documents = normalize_sources([FIXTURES / "multi-document.yaml"])
    assert [document["metadata"]["outline_level"] for document in documents] == ["series", "volume"]
    assert documents[0]["outline"]["forbidden_reveals"][0]["content"] == "不得提前公开答案"


def test_node_ids_are_stable_across_meaningless_whitespace(tmp_path):
    first = tmp_path / "first.txt"
    second = tmp_path / "second.txt"
    first.write_text("章节：\n1. 一段  带空格的内容。\n", encoding="utf-8")
    second.write_text("章节：\n1. 一段 带空格的内容。\n", encoding="utf-8")
    kwargs = dict(story_id="fixture-story", timeline_id="main", level="chapter", volume=1, chapter=1)
    [left] = normalize_sources([first], **kwargs)
    [right] = normalize_sources([second], **kwargs)
    assert left["outline"]["nodes"][0]["node_id"] == right["outline"]["nodes"][0]["node_id"]


def test_source_hash_is_stable_for_repeated_parse():
    kwargs = dict(story_id="fixture-story", timeline_id="main", level="chapter", volume=4, chapter=18)
    [left] = normalize_sources([FIXTURES / "chapter-natural.txt"], **kwargs)
    [right] = normalize_sources([FIXTURES / "chapter-natural.txt"], **kwargs)
    assert left["metadata"]["source_hash"] == right["metadata"]["source_hash"]


def test_source_hash_includes_cli_supplied_semantic_metadata():
    kwargs = dict(story_id="fixture-story", timeline_id="main", level="chapter", volume=4, chapter=18)
    [left] = normalize_sources([FIXTURES / "chapter-natural.txt"], title="标题甲", **kwargs)
    [right] = normalize_sources([FIXTURES / "chapter-natural.txt"], title="标题乙", **kwargs)
    assert left["metadata"]["source_hash"] != right["metadata"]["source_hash"]


def test_source_hash_includes_stack_relevant_status():
    kwargs = dict(story_id="fixture-story", timeline_id="main", level="chapter", volume=4, chapter=18)
    [draft] = normalize_sources([FIXTURES / "chapter-natural.txt"], status="draft", **kwargs)
    [active] = normalize_sources([FIXTURES / "chapter-natural.txt"], status="active", **kwargs)
    assert draft["metadata"]["source_hash"] != active["metadata"]["source_hash"]


def test_missing_explicit_level_fails_conservatively():
    with pytest.raises(OutlineError, match="明确声明"):
        normalize_sources(
            [FIXTURES / "chapter-natural.txt"], story_id="fixture-story", timeline_id="main",
        )


def test_cli_metadata_conflict_is_rejected():
    with pytest.raises(OutlineError, match="冲突"):
        normalize_sources([FIXTURES / "multi-document.yaml"], story_id="another-story")


def test_malformed_block_boundary_fails_instead_of_merging(tmp_path):
    source = tmp_path / "bad.md"
    source.write_text(":::outline\nlevel: series\n:::\n内容", encoding="utf-8")
    with pytest.raises(OutlineError, match="边界"):
        parse_outline_source(source, workspace_root=tmp_path)
