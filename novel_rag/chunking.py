from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .documents import RagDocument


@dataclass(frozen=True)
class Chunk:
    ordinal: int
    text: str
    metadata: dict[str, Any] = field(default_factory=dict)


def chunk_text(text: str, target_chars: int = 1200, max_chars: int = 2500) -> list[Chunk]:
    """Split at paragraph boundaries; never split a short paragraph mechanically."""
    paragraphs = [part.strip() for part in text.replace("\r\n", "\n").split("\n\n") if part.strip()]
    if not paragraphs:
        return []
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for paragraph in paragraphs:
        addition = len(paragraph) + (2 if current else 0)
        if current and size + addition > target_chars:
            chunks.append("\n\n".join(current))
            current, size = [], 0
        if len(paragraph) > max_chars:
            # Long structured fields are retained as one unit. Scene-aware importers
            # should create smaller source documents before indexing.
            if current:
                chunks.append("\n\n".join(current))
                current, size = [], 0
            chunks.append(paragraph)
            continue
        current.append(paragraph)
        size += addition
    if current:
        chunks.append("\n\n".join(current))
    return [Chunk(ordinal=index, text=value) for index, value in enumerate(chunks)]


def chunk_document(document: "RagDocument") -> list[Chunk]:
    """Create traceable Outline chunks while preserving legacy paragraph chunking."""
    if document.metadata.get("document_type") != "outline":
        return chunk_text(document.searchable_text())
    outline = document.body.get("outline", {}) if isinstance(document.body, dict) else {}
    if not isinstance(outline, dict):
        return chunk_text(document.searchable_text())
    base = {
        key: document.metadata.get(key)
        for key in (
            "document_key", "outline_level", "outline_id", "volume", "chapter", "scene"
        )
    }
    chunks: list[Chunk] = []

    def append(text: str, **metadata: Any) -> None:
        clean = text.strip()
        if clean:
            chunks.append(Chunk(len(chunks), clean, {**base, **metadata}))

    title = str(document.metadata.get("title", ""))
    summary_parts = [title]
    for key in ("summary", "opening_state", "required_result", "ending_state"):
        value = outline.get(key)
        if value not in (None, "", [], {}):
            summary_parts.append(f"{key}: {_outline_text(value)}")
    scene_context = outline.get("scene_context")
    if isinstance(scene_context, dict) and scene_context:
        summary_parts.append(f"scene_context: {_outline_text(scene_context)}")
    append("\n".join(summary_parts), field="summary")

    list_fields = (
        "goals", "must_happen", "must_preserve", "should_happen", "may_happen",
        "must_not_happen", "required_events", "required_order", "required_dialogue",
        "required_images", "required_reveals", "forbidden_reveals", "character_changes",
        "relationship_changes", "future_hooks",
    )
    for field_name in list_fields:
        values = outline.get(field_name, [])
        if not isinstance(values, list):
            continue
        for item in values:
            if isinstance(item, dict):
                item_id = item.get("constraint_id") or item.get("node_id")
                content = item.get("content", item)
            else:
                item_id, content = None, item
            append(
                f"{title}\n{field_name}: {_outline_text(content)}",
                field=field_name,
                constraint_id=item_id,
                node_id=item_id,
            )
    for node in outline.get("nodes", []) if isinstance(outline.get("nodes", []), list) else []:
        if not isinstance(node, dict):
            append(f"{title}\nnodes: {_outline_text(node)}", field="nodes")
            continue
        append(
            f"{title}\nnode {node.get('order', '')} {node.get('title', '')}\n{_outline_text(node.get('content', ''))}",
            field="nodes",
            node_id=node.get("node_id"),
        )
    return chunks


def _outline_text(value: Any) -> str:
    if isinstance(value, dict):
        return " ".join(f"{key}: {_outline_text(child)}" for key, child in value.items())
    if isinstance(value, list):
        return " ".join(_outline_text(child) for child in value)
    return "" if value is None else str(value)
