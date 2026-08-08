from __future__ import annotations

import json
import os
import re
import sqlite3
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .chunking import chunk_document
from .config import DEFAULT_SEARCH_STATUSES
from .documents import RagDocument, metadata_json
from .layout import SHARED_STORY_ID, SHARED_TIMELINE_ID, shared_index_path, story_index_path



# CJK runs are one giant token under FTS5 unicode61, so Chinese text is also
# indexed as character bigrams (single-char runs as unigrams) and searched
# through a separate n-gram route instead of the MATCH-only path.
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")


def cjk_ngrams(text: str) -> set[str]:
    grams: set[str] = set()
    for run in _CJK_RE.findall(text):
        if len(run) == 1:
            grams.add(run)
            continue
        grams.update(run[index:index + 2] for index in range(len(run) - 1))
    return grams

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
  document_id TEXT PRIMARY KEY, source_file TEXT NOT NULL, story_id TEXT NOT NULL,
  timeline_id TEXT NOT NULL, document_type TEXT NOT NULL, status TEXT NOT NULL,
  version TEXT NOT NULL, title TEXT NOT NULL, metadata_json TEXT NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks USING fts5(
  chunk_id UNINDEXED, document_id UNINDEXED, content, metadata_json UNINDEXED,
  tokenize='unicode61'
);
CREATE TABLE IF NOT EXISTS chunk_ngrams (
  ngram TEXT NOT NULL, chunk_id TEXT NOT NULL, document_id TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS chunk_ngrams_ngram_idx ON chunk_ngrams(ngram);
CREATE INDEX IF NOT EXISTS chunk_ngrams_chunk_idx ON chunk_ngrams(chunk_id);
"""


@dataclass(frozen=True)
class SearchResult:
    document_id: str
    title: str
    document_type: str
    status: str
    source_file: str
    score: float
    content: str
    metadata: dict[str, Any]


@dataclass(frozen=True)
class IndexBuildResult:
    scope: str
    path: Path
    document_count: int
    chunk_count: int


@dataclass(frozen=True)
class IndexedDocument:
    document_id: str
    source_file: str
    story_id: str
    timeline_id: str
    document_type: str
    status: str
    version: str
    title: str
    metadata: dict[str, Any]


class SqliteIndex:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.executescript(SCHEMA)
        return connection

    def connect_readonly(self) -> sqlite3.Connection:
        if not self.path.exists():
            raise FileNotFoundError(f"索引不存在: {self.path}")
        connection = sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        return connection

    def rebuild(self, documents: list[RagDocument]) -> tuple[int, int]:
        connection = self.connect()
        try:
            with connection:
                connection.execute("DROP TABLE IF EXISTS chunk_ngrams")
                connection.execute("DROP TABLE IF EXISTS chunks")
                connection.execute("DROP TABLE IF EXISTS documents")
                connection.executescript(SCHEMA)
                chunk_count = 0
                for document in documents:
                    m = document.metadata
                    connection.execute(
                        "INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (document.document_id, str(document.path), str(m["story_id"]), str(m["timeline_id"]),
                         str(m["document_type"]), str(m["status"]), str(m["version"]), str(m["title"]), metadata_json(m)),
                    )
                    for chunk in chunk_document(document):
                        connection.execute(
                            "INSERT INTO chunks(chunk_id, document_id, content, metadata_json) VALUES (?, ?, ?, ?)",
                            (
                                f"{document.document_id}:{chunk.ordinal}",
                                document.document_id,
                                chunk.text,
                                json.dumps(chunk.metadata, ensure_ascii=False, sort_keys=True),
                            ),
                        )
                        for gram in cjk_ngrams(chunk.text):
                            connection.execute(
                                "INSERT INTO chunk_ngrams(ngram, chunk_id, document_id) VALUES (?, ?, ?)",
                                (gram, f"{document.document_id}:{chunk.ordinal}", document.document_id),
                            )
                        chunk_count += 1
        finally:
            connection.close()
        return len(documents), chunk_count

    def search(self, query: str, story_id: str, timeline_id: str, *, document_types: list[str] | None = None,
               statuses: list[str] | None = None, limit: int = 6) -> list[SearchResult]:
        normalized = query.strip()
        # Query routing: CJK queries use the character n-gram route; ASCII and
        # other latin scripts keep the FTS5 MATCH route.
        if _CJK_RE.search(normalized):
            return self._search_cjk(
                normalized, story_id, timeline_id,
                document_types=document_types, statuses=statuses, limit=limit,
            )
        if not normalized:
            raise ValueError("query 不能为空")
        # Treat CLI input as literal terms instead of exposing FTS5 operators.
        query = " ".join(f'"{term.replace(chr(34), chr(34) * 2)}"' for term in normalized.split())
        statuses = statuses or list(DEFAULT_SEARCH_STATUSES)
        clauses = ["chunks MATCH ?", "d.story_id = ?", "d.timeline_id = ?"]
        params: list[Any] = [query, story_id, timeline_id]
        clauses.append(f"d.status IN ({','.join('?' for _ in statuses)})")
        params.extend(statuses)
        if document_types:
            clauses.append(f"d.document_type IN ({','.join('?' for _ in document_types)})")
            params.extend(document_types)
        params.append(limit)
        sql = f"""
          SELECT d.*, chunks.content, bm25(chunks) AS rank
          FROM chunks JOIN documents d ON d.document_id = chunks.document_id
          WHERE {' AND '.join(clauses)} ORDER BY rank LIMIT ?
        """
        connection = self.connect_readonly()
        try:
            rows = connection.execute(sql, params).fetchall()
        finally:
            connection.close()
        return [SearchResult(
            document_id=row["document_id"], title=row["title"], document_type=row["document_type"],
            status=row["status"], source_file=row["source_file"], score=-float(row["rank"]),
            content=row["content"], metadata=json.loads(row["metadata_json"]),
        ) for row in rows]

    def _search_cjk(
        self,
        query: str,
        story_id: str,
        timeline_id: str,
        *,
        document_types: list[str] | None = None,
        statuses: list[str] | None = None,
        limit: int = 6,
    ) -> list[SearchResult]:
        grams = cjk_ngrams(query)
        if not grams:
            return []
        statuses = statuses or list(DEFAULT_SEARCH_STATUSES)
        clauses = ["d.story_id = ?", "d.timeline_id = ?"]
        params: list[Any] = [story_id, timeline_id]
        clauses.append(f"d.status IN ({','.join('?' for _ in statuses)})")
        params.extend(statuses)
        if document_types:
            clauses.append(f"d.document_type IN ({','.join('?' for _ in document_types)})")
            params.extend(document_types)
        placeholders = ",".join("?" for _ in grams)
        sql = f"""
          SELECT d.*, chunks.content, COUNT(*) AS hits
          FROM chunk_ngrams n
          JOIN chunks ON chunks.chunk_id = n.chunk_id
          JOIN documents d ON d.document_id = n.document_id
          WHERE n.ngram IN ({placeholders}) AND {' AND '.join(clauses)}
          GROUP BY chunks.chunk_id
          ORDER BY hits DESC
          LIMIT ?
        """
        params = [*grams, *params, limit]
        connection = self.connect_readonly()
        try:
            rows = connection.execute(sql, params).fetchall()
        finally:
            connection.close()
        return [SearchResult(
            document_id=row["document_id"], title=row["title"], document_type=row["document_type"],
            status=row["status"], source_file=row["source_file"], score=float(row["hits"]),
            content=row["content"], metadata=json.loads(row["metadata_json"]),
        ) for row in rows]
    def filter_documents(
        self,
        story_id: str,
        timeline_id: str,
        *,
        document_type: str | None = None,
        statuses: list[str] | None = None,
        metadata_filters: dict[str, Any] | None = None,
    ) -> list[IndexedDocument]:
        """Return documents by exact metadata without semantic/vector fallback."""
        if not self.path.exists():
            raise FileNotFoundError(f"索引不存在: {self.path}")
        statuses = statuses or list(DEFAULT_SEARCH_STATUSES)
        clauses = ["story_id = ?", "timeline_id = ?"]
        params: list[Any] = [story_id, timeline_id]
        clauses.append(f"status IN ({','.join('?' for _ in statuses)})")
        params.extend(statuses)
        if document_type:
            clauses.append("document_type = ?")
            params.append(document_type)
        for key, value in (metadata_filters or {}).items():
            if not key.replace("_", "").isalnum():
                raise ValueError(f"无效元数据过滤字段: {key!r}")
            if value is None:
                clauses.append(f"json_extract(metadata_json, '$.{key}') IS NULL")
            else:
                clauses.append(f"json_extract(metadata_json, '$.{key}') = ?")
                params.append(value)
        connection = self.connect_readonly()
        try:
            rows = connection.execute(
                f"SELECT * FROM documents WHERE {' AND '.join(clauses)} ORDER BY source_file",
                params,
            ).fetchall()
        finally:
            connection.close()
        return [IndexedDocument(
            document_id=row["document_id"], source_file=row["source_file"],
            story_id=row["story_id"], timeline_id=row["timeline_id"],
            document_type=row["document_type"], status=row["status"],
            version=row["version"], title=row["title"],
            metadata=json.loads(row["metadata_json"]),
        ) for row in rows]


def rebuild_scope_index_atomically(
    index_directory: Path,
    documents: list[RagDocument],
    *,
    story_id: str | None = None,
) -> IndexBuildResult:
    """Rebuild exactly one isolated partition and atomically replace its DB.

    This deliberately does not enumerate or remove any other story database.
    Callers remain responsible for validating the supplied document set.
    """
    if story_id is None:
        scope = "shared"
        target = shared_index_path(index_directory)
        expected_story = SHARED_STORY_ID
    else:
        scope = story_id
        target = story_index_path(index_directory, story_id)
        expected_story = story_id
    wrong_scope = sorted({
        str(document.metadata.get("story_id", ""))
        for document in documents
        if str(document.metadata.get("story_id", "")) != expected_story
    })
    if wrong_scope:
        raise ValueError(f"索引文档越过目标 scope: {wrong_scope}")

    target.parent.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    temporary = target.with_name(f".{target.name}.{token}.tmp")
    backup = target.with_name(f".{target.name}.{token}.bak")
    replaced = False
    try:
        document_count, chunk_count = SqliteIndex(temporary).rebuild(documents)
        if target.exists():
            os.replace(target, backup)
        os.replace(temporary, target)
        replaced = True
        return IndexBuildResult(scope, target, document_count, chunk_count)
    except Exception:
        if replaced and target.exists():
            target.unlink()
        if backup.exists():
            os.replace(backup, target)
        raise
    finally:
        temporary.unlink(missing_ok=True)
        if replaced:
            backup.unlink(missing_ok=True)


def rebuild_isolated_indexes(
    index_directory: Path,
    documents: list[RagDocument],
    story_ids: list[str],
) -> list[IndexBuildResult]:
    story_directory = index_directory / "stories"
    story_directory.mkdir(parents=True, exist_ok=True)
    expected_story_paths = {story_index_path(index_directory, story_id).resolve() for story_id in story_ids}
    for stale_path in story_directory.glob("*.db"):
        if stale_path.resolve() not in expected_story_paths:
            stale_path.unlink()
    shared_documents = [
        document for document in documents if document.metadata.get("story_id") == SHARED_STORY_ID
    ]
    results: list[IndexBuildResult] = []
    shared_path = shared_index_path(index_directory)
    document_count, chunk_count = SqliteIndex(shared_path).rebuild(shared_documents)
    results.append(IndexBuildResult("shared", shared_path, document_count, chunk_count))
    for story_id in story_ids:
        story_documents = [
            document for document in documents if document.metadata.get("story_id") == story_id
        ]
        path = story_index_path(index_directory, story_id)
        document_count, chunk_count = SqliteIndex(path).rebuild(story_documents)
        results.append(IndexBuildResult(story_id, path, document_count, chunk_count))
    return results


def search_isolated(
    index_directory: Path,
    query: str,
    story_id: str,
    timeline_id: str,
    *,
    document_types: list[str] | None = None,
    statuses: list[str] | None = None,
    limit: int = 6,
    include_shared: bool = True,
) -> list[SearchResult]:
    story_path = story_index_path(index_directory, story_id)
    if not story_path.exists():
        raise FileNotFoundError(f"小说索引不存在，请先执行 index: {story_path}")
    candidates = SqliteIndex(story_path).search(
        query,
        story_id,
        timeline_id,
        document_types=document_types,
        statuses=statuses,
        limit=limit,
    )
    if include_shared:
        shared_path = shared_index_path(index_directory)
        if not shared_path.exists():
            raise FileNotFoundError(f"共享系统索引不存在，请先执行 index: {shared_path}")
        candidates.extend(
            SqliteIndex(shared_path).search(
                query,
                SHARED_STORY_ID,
                SHARED_TIMELINE_ID,
                document_types=document_types,
                statuses=statuses,
                limit=limit,
            )
        )
    deduplicated: dict[str, SearchResult] = {}
    for item in candidates:
        previous = deduplicated.get(item.document_id)
        if previous is None or item.score > previous.score:
            deduplicated[item.document_id] = item
    # Canon is fact authority; Reference is searchable context only. This tie-in
    # affects only the new Reference type and preserves ordering among old types.
    authority = {"canon": 2, "reference": 1}
    return sorted(
        deduplicated.values(),
        key=lambda item: (authority.get(item.document_type, 2), item.score),
        reverse=True,
    )[:limit]
