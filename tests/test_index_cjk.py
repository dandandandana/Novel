"""CJK n-gram index and query routing tests."""

from pathlib import Path

from novel_rag.documents import RagDocument
from novel_rag.index import SqliteIndex, cjk_ngrams


def doc(path: Path, story: str, timeline: str, status: str, title: str, text: str) -> RagDocument:
    return RagDocument(path, {
        "story_id": story, "timeline_id": timeline, "document_type": "history",
        "title": title, "status": status, "version": "1.0",
    }, {"content": text})


def test_cjk_ngrams_are_character_bigrams_with_single_char_runs() -> None:
    assert cjk_ngrams("主角登场") == {"主角", "角登", "登场"}
    assert cjk_ngrams("龙") == {"龙"}
    assert cjk_ngrams("Ruler 主角") == {"主角"}
    assert cjk_ngrams("plain ascii") == set()


def test_cjk_route_finds_substring_inside_long_cjk_run(tmp_path) -> None:
    index = SqliteIndex(tmp_path / "rag.db")
    index.rebuild([
        doc(tmp_path / "a.yaml", "s1", "main", "canon", "森林", "森林里的小屋出现神秘人"),
        doc(tmp_path / "b.yaml", "s1", "main", "canon", "海边", "海边的小屋"),
    ])
    results = index.search("小屋", "s1", "main")
    assert {result.title for result in results} == {"森林", "海边"}
    results = index.search("里的", "s1", "main")
    assert {result.title for result in results} == {"森林"}


def test_cjk_route_ranks_higher_overlap_first_and_respects_scope(tmp_path) -> None:
    index = SqliteIndex(tmp_path / "rag.db")
    index.rebuild([
        doc(tmp_path / "a.yaml", "s1", "main", "canon", "full", "主角登场大战"),
        doc(tmp_path / "b.yaml", "s1", "main", "canon", "partial", "主角"),
        doc(tmp_path / "c.yaml", "s2", "main", "canon", "other-story", "主角登场大战"),
        doc(tmp_path / "d.yaml", "s1", "main", "draft", "draft", "主角登场大战"),
    ])
    results = index.search("主角登场", "s1", "main")
    assert [result.title for result in results] == ["full", "partial"]


def test_ascii_queries_keep_fts_route(tmp_path) -> None:
    index = SqliteIndex(tmp_path / "rag.db")
    index.rebuild([
        doc(tmp_path / "a.yaml", "s1", "main", "canon", "ascii", "REF_SENTINEL only"),
        doc(tmp_path / "b.yaml", "s1", "main", "canon", "cjk", "主角"),
    ])
    results = index.search("REF_SENTINEL", "s1", "main")
    assert [result.title for result in results] == ["ascii"]
