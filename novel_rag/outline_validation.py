"""Pure Outline storage and version-relation validation.

This module is deliberately independent from the Outline import workflow and the
document-loading service.  Both layers use these functions as the single source
of truth for the cross-document checks performed during a full library load.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from .documents import RagDocument
from .layout import outline_document_path


def validate_outline_storage_path(
    library_root: Path,
    path: Path,
    metadata: dict,
) -> list[str]:
    """Validate that an Outline is stored at its canonical path."""

    try:
        expected = outline_document_path(
            library_root,
            str(metadata.get("story_id", "")),
            str(metadata.get("outline_level", "")),
            timeline_id=str(metadata.get("timeline_id", "main")),
            volume=metadata.get("volume"),
            chapter=metadata.get("chapter"),
            scene=metadata.get("scene"),
            outline_id=str(metadata.get("outline_id", "main")),
        ).resolve()
    except ValueError as exc:
        return [str(exc)]

    actual = path.resolve()
    if metadata.get("status") in {"deprecated", "archived"}:
        if "deprecated" not in actual.parts and "archive" not in actual.parts:
            return ["deprecated/archived Outline 必须位于可追溯归档目录"]
        return []
    return [] if actual == expected else [f"Outline 路径与 metadata 坐标不一致，应为 {expected}"]


def validate_outline_version_relations(
    documents: Iterable[RagDocument],
) -> list[tuple[Path, str]]:
    """Validate active Outline ``supersedes`` references."""

    outlines = [document for document in documents if document.metadata.get("document_type") == "outline"]
    by_id = {document.document_id: document for document in outlines}
    errors: list[tuple[Path, str]] = []
    for document in outlines:
        if document.metadata.get("status") != "active":
            continue
        supersedes = document.metadata.get("supersedes")
        references = supersedes if isinstance(supersedes, list) else ([supersedes] if supersedes else [])
        for reference in references:
            previous = by_id.get(str(reference))
            if previous is None:
                errors.append((document.path, f"Outline supersedes 未指向已入库文档: {reference}"))
                continue
            if previous.metadata.get("status") not in {"deprecated", "archived"}:
                errors.append((document.path, f"Outline supersedes 必须指向 deprecated/archived 文档: {reference}"))
            if previous.metadata.get("document_key") != document.metadata.get("document_key"):
                errors.append((document.path, f"Outline supersedes 跨越 document_key: {reference}"))
    return errors
