from pathlib import Path

from novel_rag.chunking import chunk_document, chunk_text
from novel_rag.documents import RagDocument


def test_chunking_keeps_paragraphs_intact():
    chunks = chunk_text("第一段。\n\n第二段比较长。\n\n第三段。", target_chars=10)
    assert [chunk.text for chunk in chunks] == ["第一段。", "第二段比较长。", "第三段。"]


def test_empty_text_has_no_chunks():
    assert chunk_text("  \n\n ") == []


def test_outline_chunking_keeps_nodes_and_constraint_trace():
    document = RagDocument(
        Path("outline.yaml"),
        {
            "document_id": "outline-test-v1.0", "document_key": "s|main|chapter|4|18||x",
            "story_id": "s", "timeline_id": "main", "document_type": "outline",
            "outline_level": "chapter", "outline_id": "x", "title": "章节细纲",
            "volume": 4, "chapter": 18, "scene": None, "status": "active", "version": "1.0",
        },
        {"outline": {
            "summary": "摘要",
            "forbidden_reveals": [{"constraint_id": "forbid-1", "content": "不能泄露答案"}],
            "nodes": [{"node_id": "node-1", "order": 1, "title": "", "content": "完整长节点，不应机械拆散。"}],
        }},
    )
    chunks = chunk_document(document)
    assert [chunk.metadata.get("field") for chunk in chunks] == ["summary", "forbidden_reveals", "nodes"]
    assert chunks[1].metadata["constraint_id"] == "forbid-1"
    assert chunks[2].metadata["node_id"] == "node-1"
    assert chunks[2].metadata["volume"] == 4
    assert "完整长节点，不应机械拆散。" in chunks[2].text
