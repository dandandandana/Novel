"""Strict internal Semantic Result contracts for Outline and Knowledge.

DeepSeek JSON Object mode only guarantees syntactically valid JSON.  These
parsers are therefore the server-owned conformance boundary.  They accept a
raw assistant content string, reject every shape not in the frozen internal
contract, and never repair or fill missing values silently.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Callable, Mapping, Sequence

from ..knowledge.contracts import KNOWLEDGE_KIND_TO_DOCUMENT_TYPE
from ..proposal_shared.contracts import ProposalExecutionFailure


MAX_SEMANTIC_DOCUMENTS = 256
MAX_TEMPORARY_KEY_LENGTH = 128
MAX_TITLE_LENGTH = 512
MAX_CONTENT_LENGTH = 200_000
MAX_ADVISORY_LENGTH = 8_000
MAX_TAGS = 32
MAX_TAG_LENGTH = 128
MAX_DEPENDENCIES = 32
MAX_DEPENDENCY_LENGTH = 128
MAX_COORDINATE_KEYS = 3

OUTLINE_LEVELS = frozenset({"series", "volume", "chapter", "scene"})
OUTLINE_SEMANTIC_SCHEMA_VERSION = "outline-semantic-v0.1"
KNOWLEDGE_SEMANTIC_SCHEMA_VERSION = "knowledge-semantic-v0.1"
KNOWLEDGE_KINDS = frozenset(KNOWLEDGE_KIND_TO_DOCUMENT_TYPE)


class _DuplicateKey(ValueError):
    def __init__(self, key: str) -> None:
        self.key = key
        super().__init__(key)


def _object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateKey(key)
        result[key] = value
    return result


def _invalid(path: str, reason: str, *, call_id: str | None) -> None:
    # Never include the offending value: it may be model output containing
    # source material.  Paths and fixed reasons are safe diagnostics.
    raise ProposalExecutionFailure(
        "SEMANTIC_SCHEMA_INVALID",
        f"Proposal semantic output is invalid at {path}: {reason}.",
        retryable=False,
        call_id=call_id,
        provider_error_category="schema",
    )


def _parse_root(raw: str, *, call_id: str | None) -> dict[str, Any]:
    if not isinstance(raw, str) or not raw.strip():
        raise ProposalExecutionFailure(
            "PROVIDER_EMPTY_RESPONSE",
            "Proposal provider returned empty assistant content.",
            retryable=True,
            call_id=call_id,
            provider_error_category="empty_response",
        )
    try:
        value = json.loads(raw, object_pairs_hook=_object_pairs)
    except _DuplicateKey:
        raise ProposalExecutionFailure(
            "SEMANTIC_SCHEMA_INVALID",
            "Proposal semantic output is invalid at $: duplicate field.",
            retryable=False,
            call_id=call_id,
            provider_error_category="schema",
        ) from None
    except (TypeError, ValueError, json.JSONDecodeError):
        raise ProposalExecutionFailure(
            "PROVIDER_MALFORMED_JSON",
            "Proposal provider returned malformed JSON.",
            retryable=False,
            call_id=call_id,
            provider_error_category="malformed_json",
        ) from None
    if not isinstance(value, dict):
        _invalid("$", "root must be an object", call_id=call_id)
    return value


def _exact_keys(
    value: Mapping[str, Any],
    allowed: set[str],
    required: set[str],
    path: str,
    *,
    call_id: str | None,
) -> None:
    unknown = set(value) - allowed
    if unknown:
        _invalid(path, "unknown field", call_id=call_id)
    missing = required - set(value)
    if missing:
        _invalid(path, "missing required field", call_id=call_id)


def _string(
    value: Any,
    path: str,
    *,
    call_id: str | None,
    max_length: int,
    non_empty: bool = True,
) -> str:
    if not isinstance(value, str):
        _invalid(path, "must be a string", call_id=call_id)
    if non_empty and not value.strip():
        _invalid(path, "must not be empty", call_id=call_id)
    if len(value) > max_length:
        _invalid(path, "exceeds length limit", call_id=call_id)
    if any(ord(char) < 0x20 and char not in "\t\n\r" for char in value):
        _invalid(path, "contains a control character", call_id=call_id)
    return value


def _optional_string(
    value: Any,
    path: str,
    *,
    call_id: str | None,
    max_length: int,
) -> str | None:
    if value is None:
        return None
    return _string(value, path, call_id=call_id, max_length=max_length)


def _freeze(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({str(key): _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    return value


@dataclass(frozen=True, slots=True)
class OutlineSemanticDocument:
    temporary_key: str
    level: str
    title: str
    content: str
    parent_temporary_key: str | None
    suggested_coordinate: Mapping[str, int] | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self.suggested_coordinate is not None:
            object.__setattr__(self, "suggested_coordinate", _freeze(self.suggested_coordinate))


@dataclass(frozen=True, slots=True)
class OutlineSemanticResult:
    schema_version: str
    documents: tuple[OutlineSemanticDocument, ...]

    @classmethod
    def parse(cls, raw: str, *, call_id: str | None = None) -> "OutlineSemanticResult":
        return parse_outline_semantic_result(raw, call_id=call_id)


@dataclass(frozen=True, slots=True)
class KnowledgeSemanticDocument:
    temporary_key: str
    title: str
    content: str
    knowledge_kind: str
    entity: str | None = None
    tags: tuple[str, ...] = ()
    suggested_dependencies: tuple[str, ...] = ()
    semantic_conflict_advisory: str | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class KnowledgeSemanticResult:
    schema_version: str
    documents: tuple[KnowledgeSemanticDocument, ...]

    @classmethod
    def parse(cls, raw: str, *, call_id: str | None = None) -> "KnowledgeSemanticResult":
        return parse_knowledge_semantic_result(raw, call_id=call_id)


_OUTLINE_ROOT_ALLOWED = {"schema_version", "documents"}
_OUTLINE_ROOT_REQUIRED = {"schema_version", "documents"}
_OUTLINE_DOC_ALLOWED = {
    "temporary_key",
    "level",
    "title",
    "content",
    "parent_temporary_key",
    "suggested_coordinate",
}
_OUTLINE_DOC_REQUIRED = {
    "temporary_key",
    "level",
    "title",
    "content",
    "parent_temporary_key",
}

_KNOWLEDGE_ROOT_ALLOWED = {"schema_version", "documents"}
_KNOWLEDGE_ROOT_REQUIRED = {"schema_version", "documents"}
_KNOWLEDGE_DOC_ALLOWED = {
    "temporary_key",
    "title",
    "content",
    "knowledge_kind",
    "entity",
    "tags",
    "suggested_dependencies",
    "semantic_conflict_advisory",
}
_KNOWLEDGE_DOC_REQUIRED = {"temporary_key", "title", "content", "knowledge_kind"}


def _documents(value: Any, path: str, *, call_id: str | None) -> list[Mapping[str, Any]]:
    if not isinstance(value, list):
        _invalid(path, "must be an array", call_id=call_id)
    if not value or len(value) > MAX_SEMANTIC_DOCUMENTS:
        _invalid(path, "document count is outside the allowed range", call_id=call_id)
    result: list[Mapping[str, Any]] = []
    for index, row in enumerate(value):
        item_path = f"{path}[{index}]"
        if not isinstance(row, dict):
            _invalid(item_path, "must be an object", call_id=call_id)
        result.append(row)
    return result


def _temporary_key(value: Any, path: str, *, call_id: str | None) -> str:
    key = _string(value, path, call_id=call_id, max_length=MAX_TEMPORARY_KEY_LENGTH)
    if any(char.isspace() for char in key):
        _invalid(path, "must not contain whitespace", call_id=call_id)
    return key


def _coordinate(value: Any, path: str, *, call_id: str | None) -> Mapping[str, int] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        _invalid(path, "must be an object or null", call_id=call_id)
    allowed = {"volume", "chapter", "scene"}
    if set(value) - allowed or len(value) > MAX_COORDINATE_KEYS:
        _invalid(path, "contains an unknown coordinate field", call_id=call_id)
    result: dict[str, int] = {}
    for key, item in value.items():
        if isinstance(item, bool) or not isinstance(item, int) or item < 1:
            _invalid(f"{path}.{key}", "must be a positive integer", call_id=call_id)
        result[key] = item
    return MappingProxyType(result)


def _string_array(
    value: Any,
    path: str,
    *,
    call_id: str | None,
    max_count: int,
    max_length: int,
) -> tuple[str, ...]:
    if not isinstance(value, list):
        _invalid(path, "must be an array", call_id=call_id)
    if len(value) > max_count:
        _invalid(path, "contains too many items", call_id=call_id)
    result: list[str] = []
    for index, item in enumerate(value):
        result.append(
            _string(item, f"{path}[{index}]", call_id=call_id, max_length=max_length)
        )
    if len(set(result)) != len(result):
        _invalid(path, "contains duplicate values", call_id=call_id)
    return tuple(result)


def _validate_parent_graph(
    docs: Sequence[OutlineSemanticDocument], *, call_id: str | None
) -> None:
    by_key = {doc.temporary_key: doc for doc in docs}
    for index, doc in enumerate(docs):
        parent = doc.parent_temporary_key
        if parent is not None and parent not in by_key:
            _invalid(
                f"documents[{index}].parent_temporary_key",
                "parent temporary_key does not exist",
                call_id=call_id,
            )
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(key: str) -> None:
        if key in visiting:
            _invalid("documents", "parent cycle detected", call_id=call_id)
        if key in visited:
            return
        visiting.add(key)
        parent = by_key[key].parent_temporary_key
        if parent is not None:
            visit(parent)
        visiting.remove(key)
        visited.add(key)

    for key in by_key:
        visit(key)


def parse_outline_semantic_result(
    raw: str, *, call_id: str | None = None
) -> OutlineSemanticResult:
    payload = _parse_root(raw, call_id=call_id)
    _exact_keys(
        payload,
        _OUTLINE_ROOT_ALLOWED,
        _OUTLINE_ROOT_REQUIRED,
        "$",
        call_id=call_id,
    )
    version = _string(
        payload["schema_version"],
        "$.schema_version",
        call_id=call_id,
        max_length=64,
    )
    if version != OUTLINE_SEMANTIC_SCHEMA_VERSION:
        _invalid("$.schema_version", "unsupported version", call_id=call_id)
    rows = _documents(payload["documents"], "$.documents", call_id=call_id)
    docs: list[OutlineSemanticDocument] = []
    seen: set[str] = set()
    for index, row in enumerate(rows):
        path = f"$.documents[{index}]"
        _exact_keys(row, _OUTLINE_DOC_ALLOWED, _OUTLINE_DOC_REQUIRED, path, call_id=call_id)
        temporary_key = _temporary_key(row["temporary_key"], f"{path}.temporary_key", call_id=call_id)
        if temporary_key in seen:
            _invalid(f"{path}.temporary_key", "duplicate temporary_key", call_id=call_id)
        seen.add(temporary_key)
        level = _string(row["level"], f"{path}.level", call_id=call_id, max_length=32)
        if level not in OUTLINE_LEVELS:
            _invalid(f"{path}.level", "invalid enum", call_id=call_id)
        title = _string(row["title"], f"{path}.title", call_id=call_id, max_length=MAX_TITLE_LENGTH)
        content = _string(
            row["content"],
            f"{path}.content",
            call_id=call_id,
            max_length=MAX_CONTENT_LENGTH,
        )
        parent = _optional_string(
            row["parent_temporary_key"],
            f"{path}.parent_temporary_key",
            call_id=call_id,
            max_length=MAX_TEMPORARY_KEY_LENGTH,
        )
        if parent is not None and any(char.isspace() for char in parent):
            _invalid(f"{path}.parent_temporary_key", "must not contain whitespace", call_id=call_id)
        coordinate = _coordinate(
            row.get("suggested_coordinate"),
            f"{path}.suggested_coordinate",
            call_id=call_id,
        )
        docs.append(
            OutlineSemanticDocument(
                temporary_key=temporary_key,
                level=level,
                title=title,
                content=content,
                parent_temporary_key=parent,
                suggested_coordinate=coordinate,
            )
        )
    _validate_parent_graph(docs, call_id=call_id)
    return OutlineSemanticResult(schema_version=version, documents=tuple(docs))


def parse_knowledge_semantic_result(
    raw: str, *, call_id: str | None = None
) -> KnowledgeSemanticResult:
    payload = _parse_root(raw, call_id=call_id)
    _exact_keys(
        payload,
        _KNOWLEDGE_ROOT_ALLOWED,
        _KNOWLEDGE_ROOT_REQUIRED,
        "$",
        call_id=call_id,
    )
    version = _string(
        payload["schema_version"],
        "$.schema_version",
        call_id=call_id,
        max_length=64,
    )
    if version != KNOWLEDGE_SEMANTIC_SCHEMA_VERSION:
        _invalid("$.schema_version", "unsupported version", call_id=call_id)
    rows = _documents(payload["documents"], "$.documents", call_id=call_id)
    docs: list[KnowledgeSemanticDocument] = []
    seen: set[str] = set()
    for index, row in enumerate(rows):
        path = f"$.documents[{index}]"
        _exact_keys(
            row,
            _KNOWLEDGE_DOC_ALLOWED,
            _KNOWLEDGE_DOC_REQUIRED,
            path,
            call_id=call_id,
        )
        temporary_key = _temporary_key(row["temporary_key"], f"{path}.temporary_key", call_id=call_id)
        if temporary_key in seen:
            _invalid(f"{path}.temporary_key", "duplicate temporary_key", call_id=call_id)
        seen.add(temporary_key)
        title = _string(row["title"], f"{path}.title", call_id=call_id, max_length=MAX_TITLE_LENGTH)
        content = _string(
            row["content"],
            f"{path}.content",
            call_id=call_id,
            max_length=MAX_CONTENT_LENGTH,
        )
        kind = _string(row["knowledge_kind"], f"{path}.knowledge_kind", call_id=call_id, max_length=64)
        if kind not in KNOWLEDGE_KINDS:
            _invalid(f"{path}.knowledge_kind", "invalid suggestion kind", call_id=call_id)
        entity = _optional_string(row.get("entity"), f"{path}.entity", call_id=call_id, max_length=64)
        tags = _string_array(
            row.get("tags", []),
            f"{path}.tags",
            call_id=call_id,
            max_count=MAX_TAGS,
            max_length=MAX_TAG_LENGTH,
        )
        dependencies = _string_array(
            row.get("suggested_dependencies", []),
            f"{path}.suggested_dependencies",
            call_id=call_id,
            max_count=MAX_DEPENDENCIES,
            max_length=MAX_DEPENDENCY_LENGTH,
        )
        advisory = _optional_string(
            row.get("semantic_conflict_advisory"),
            f"{path}.semantic_conflict_advisory",
            call_id=call_id,
            max_length=MAX_ADVISORY_LENGTH,
        )
        docs.append(
            KnowledgeSemanticDocument(
                temporary_key=temporary_key,
                title=title,
                content=content,
                knowledge_kind=kind,
                entity=entity,
                tags=tags,
                suggested_dependencies=dependencies,
                semantic_conflict_advisory=advisory,
            )
        )
    return KnowledgeSemanticResult(schema_version=version, documents=tuple(docs))


# Naming aliases keep the boundary obvious to domain executors without
# creating a second parser or a generic ``dict[str, Any]`` result.
parse_outline_result = parse_outline_semantic_result
parse_knowledge_result = parse_knowledge_semantic_result


__all__ = [
    "KNOWLEDGE_KINDS",
    "MAX_CONTENT_LENGTH",
    "MAX_SEMANTIC_DOCUMENTS",
    "OutlineSemanticDocument",
    "OutlineSemanticResult",
    "KnowledgeSemanticDocument",
    "KnowledgeSemanticResult",
    "KNOWLEDGE_SEMANTIC_SCHEMA_VERSION",
    "OUTLINE_LEVELS",
    "OUTLINE_SEMANTIC_SCHEMA_VERSION",
    "parse_knowledge_result",
    "parse_knowledge_semantic_result",
    "parse_outline_result",
    "parse_outline_semantic_result",
]
