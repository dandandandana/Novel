from __future__ import annotations

from pathlib import Path
from typing import Iterable

from ..documents import read_yaml_mapping, registered_story_ids
from ..layout import SHARED_STORY_ID, SHARED_TIMELINE_ID, story_registry_root
from .contracts import KnowledgeScope, SHARED_IMPORT_CAPABILITY
from .errors import KnowledgeError


def resolve_scope(
    library_root: Path,
    *,
    kind: str,
    story_id: str | None,
    timeline_id: str | None,
    capabilities: Iterable[str] = (),
) -> KnowledgeScope:
    granted = set(capabilities)
    if kind == "shared":
        if SHARED_IMPORT_CAPABILITY not in granted:
            raise KnowledgeError("KNOWLEDGE_IMPORT_NOT_ALLOWED", "当前调用者无权导入共享知识")
        if story_id not in (None, SHARED_STORY_ID) or timeline_id not in (None, SHARED_TIMELINE_ID):
            raise KnowledgeError("KNOWLEDGE_SCOPE_INVALID", "共享 scope 必须是 __shared__/global")
        return KnowledgeScope("shared", SHARED_STORY_ID, SHARED_TIMELINE_ID)
    if kind != "story" or not story_id or not timeline_id:
        raise KnowledgeError("KNOWLEDGE_SCOPE_INVALID", "Story scope 必须提供 story_id 和 timeline_id")
    if story_id not in registered_story_ids(library_root):
        raise KnowledgeError("KNOWLEDGE_SCOPE_INVALID", f"未注册 story_id: {story_id}")
    rows = read_yaml_mapping(story_registry_root(library_root, story_id) / "timelines.yaml").get("timelines", [])
    valid = any(
        isinstance(row, dict)
        and str(row.get("story_id")) == story_id
        and str(row.get("timeline_id")) == timeline_id
        for row in rows if isinstance(rows, list)
    )
    if not valid:
        raise KnowledgeError("KNOWLEDGE_SCOPE_INVALID", f"timeline 不属于 story: {story_id}/{timeline_id}")
    return KnowledgeScope("story", story_id, timeline_id)

