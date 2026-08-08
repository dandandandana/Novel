from __future__ import annotations

import hashlib
import http.client
import json
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import yaml

from novel_rag.gui_api import create_server
from novel_rag.gui_middleware import GuiApplicationService
from novel_rag.proposal_execution.config import ProposalProviderConfig
from novel_rag.proposal_execution.knowledge_executor import KnowledgeProposalExecutor
from novel_rag.proposal_execution.model_client import FakeProposalModelClient
from novel_rag.proposal_execution.outline_executor import OutlineProposalExecutor
from novel_rag.runtime import RuntimeStore
from novel_rag.scaffold import create_story


OUTLINE_SEMANTIC_JSON = """{
  "schema_version": "outline-semantic-v0.1",
  "documents": [{
    "temporary_key": "chapter-1",
    "level": "chapter",
    "title": "Formal Outline Chapter",
    "content": "FORMAL_OUTLINE_SENTINEL",
    "parent_temporary_key": null,
    "suggested_coordinate": {"volume": 1, "chapter": 1}
  }]
}"""

KNOWLEDGE_SEMANTIC_JSON = """{
  "schema_version": "knowledge-semantic-v0.1",
  "documents": [{
    "temporary_key": "character-rin",
    "title": "Formal Character Reference",
    "content": "FORMAL_KNOWLEDGE_SENTINEL",
    "knowledge_kind": "character_reference",
    "entity": "character",
    "tags": [],
    "suggested_dependencies": [],
    "semantic_conflict_advisory": null
  }]
}"""

INVALID_OUTLINE_SEMANTIC_JSON = """{
  "schema_version": "outline-semantic-v0.1",
  "documents": [{
    "temporary_key": "chapter-1",
    "level": "chapter",
    "title": "Invalid Formal Outline",
    "content": "SCHEMA_FAILURE_SENTINEL",
    "parent_temporary_key": null,
    "unexpected_model_field": true
  }]
}"""


class _ReadOnlyRuntime:
    def __init__(self, library: Path) -> None:
        self.store = RuntimeStore(library)

    def list(self, *, story_id: str | None = None, status: str | None = None) -> dict[str, Any]:
        return {"runtime_tasks": self.store.list_tasks(story_id=story_id, status=status)}


def _library(tmp_path: Path) -> tuple[Path, Path]:
    library = tmp_path / "library"
    for relative, value in (
        ("registry/layout.yaml", {"layout_version": "2.0"}),
        ("registry/stories.yaml", {"stories": []}),
        ("shared/registry/module-defaults.yaml", {"modules": []}),
        ("shared/registry/version-map.yaml", {"versions": []}),
    ):
        path = library / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(value), encoding="utf-8")
    create_story(library, story_id="story-a", title="Synthetic Story")
    static_root = tmp_path / "dist"
    static_root.mkdir()
    (static_root / "index.html").write_text("<!doctype html><title>Novel GUI</title>", encoding="utf-8")
    return library, static_root


@contextmanager
def _running_server(
    library: Path,
    static_root: Path,
    *,
    outline_executor: OutlineProposalExecutor,
    knowledge_executor: KnowledgeProposalExecutor,
) -> Iterator[Any]:
    app = GuiApplicationService(
        library,
        _ReadOnlyRuntime(library),
        outline_proposal_executor=outline_executor,
        knowledge_proposal_executor=knowledge_executor,
        provider_config=ProposalProviderConfig(api_key="synthetic-test-key"),
    )
    server = create_server(host="127.0.0.1", port=0, app=app, static_root=static_root)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _request(server: Any, method: str, path: str, *, headers: dict[str, str] | None = None, body: bytes | str | None = None):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
    connection.request(method, path, body=body, headers=headers or {})
    response = connection.getresponse()
    result = response.status, dict(response.getheaders()), response.read()
    connection.close()
    return result


def _session_cookie(server: Any) -> str:
    _, headers, _ = _request(server, "GET", "/")
    return headers["Set-Cookie"].split(";", 1)[0]


def _multipart(fields: dict[str, str], *, filename: str, content: bytes) -> tuple[str, bytes]:
    boundary = "----NovelFormalPathBoundary"
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.extend([
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode(),
            value.encode("utf-8"),
            b"\r\n",
        ])
    chunks.extend([
        f"--{boundary}\r\n".encode(),
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'.encode(),
        b"Content-Type: text/markdown\r\n\r\n",
        content,
        b"\r\n",
        f"--{boundary}--\r\n".encode(),
    ])
    return boundary, b"".join(chunks)


def _mutation_headers(server: Any, cookie: str, content_type: str, body: bytes) -> dict[str, str]:
    return {
        "Cookie": cookie,
        "Origin": f"http://127.0.0.1:{server.server_port}",
        "X-Requested-With": "NovelGUI",
        "Content-Type": content_type,
        "Content-Length": str(len(body)),
    }


def _upload(server: Any, cookie: str, *, kind: str, command_id: str, content: bytes) -> dict[str, Any]:
    route = "/api/outline-imports" if kind == "outline" else "/api/knowledge-imports"
    intent = "outline_import" if kind == "outline" else "knowledge_import"
    fields = {
        "command_id": command_id,
        "scope_kind": "story",
        "story_id": "story-a",
        "timeline_id": "main",
        "upload_intent": intent,
    }
    boundary, body = _multipart(fields, filename=f"{command_id}.md", content=content)
    status, _, data = _request(
        server,
        "POST",
        route,
        headers=_mutation_headers(server, cookie, f"multipart/form-data; boundary={boundary}", body),
        body=body,
    )
    assert status == 201, data
    return json.loads(data)


def _analyze(server: Any, cookie: str, *, kind: str, import_id: str, command_id: str, snapshot_token: str) -> dict[str, Any]:
    route_prefix = "/api/outline-imports" if kind == "outline" else "/api/knowledge-imports"
    body = json.dumps({
        "target_scope": {"kind": "story", "story_id": "story-a", "timeline_id": "main"},
        "command_id": command_id,
        "expected_snapshot_token": snapshot_token,
    }, ensure_ascii=False).encode("utf-8")
    status, _, data = _request(
        server,
        "POST",
        f"{route_prefix}/{import_id}/analyze",
        headers=_mutation_headers(server, cookie, "application/json", body),
        body=body,
    )
    assert status == 202, data
    return json.loads(data)


def _proposal(server: Any, cookie: str, *, kind: str, import_id: str) -> dict[str, Any]:
    route_prefix = "/api/outline-imports" if kind == "outline" else "/api/knowledge-imports"
    query = "?kind=story&story_id=story-a&timeline_id=main"
    status, _, data = _request(
        server,
        "GET",
        f"{route_prefix}/{import_id}/proposal{query}",
        headers={"Cookie": cookie},
    )
    assert status == 200, data
    return json.loads(data)


def _production_manifest(library: Path) -> dict[str, str]:
    """Hash synthetic canonical paths; Proposal analysis may only write runtime state."""

    result: dict[str, str] = {}
    for path in sorted(library.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(library)
        if "runtime" in relative.parts:
            continue
        result[relative.as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def test_http_analyze_uses_real_outline_and_knowledge_executors(tmp_path: Path) -> None:
    library, static_root = _library(tmp_path)
    outline_client = FakeProposalModelClient(OUTLINE_SEMANTIC_JSON)
    knowledge_client = FakeProposalModelClient(KNOWLEDGE_SEMANTIC_JSON)
    outline_executor = OutlineProposalExecutor(outline_client)
    knowledge_executor = KnowledgeProposalExecutor(knowledge_client)
    before = _production_manifest(library)

    with _running_server(
        library,
        static_root,
        outline_executor=outline_executor,
        knowledge_executor=knowledge_executor,
    ) as server:
        assert isinstance(server.app.outlines.proposal_executor, OutlineProposalExecutor)
        assert isinstance(server.app.knowledge.core.proposal_executor, KnowledgeProposalExecutor)
        cookie = _session_cookie(server)

        outline = _upload(
            server,
            cookie,
            kind="outline",
            command_id="formal-outline-upload",
            content=b"outline source",
        )
        analyzed_outline = _analyze(
            server,
            cookie,
            kind="outline",
            import_id=outline["import_id"],
            command_id="formal-outline-analyze",
            snapshot_token=outline["snapshot_token"],
        )
        assert analyzed_outline["state"] == "PROPOSAL_READY"
        assert "FORMAL_OUTLINE_SENTINEL" in json.dumps(_proposal(server, cookie, kind="outline", import_id=outline["import_id"]))

        knowledge = _upload(
            server,
            cookie,
            kind="knowledge",
            command_id="formal-knowledge-upload",
            content=b"knowledge source",
        )
        analyzed_knowledge = _analyze(
            server,
            cookie,
            kind="knowledge",
            import_id=knowledge["import_id"],
            command_id="formal-knowledge-analyze",
            snapshot_token=knowledge["snapshot_token"],
        )
        assert analyzed_knowledge["state"] == "PROPOSAL_READY"
        assert "FORMAL_KNOWLEDGE_SENTINEL" in json.dumps(_proposal(server, cookie, kind="knowledge", import_id=knowledge["import_id"]))

    assert len(outline_client.calls) == 1
    assert len(knowledge_client.calls) == 1
    assert _production_manifest(library) == before


def test_schema_failure_is_stable_analysis_error_without_production_mutation(tmp_path: Path) -> None:
    library, static_root = _library(tmp_path)
    outline_client = FakeProposalModelClient(INVALID_OUTLINE_SEMANTIC_JSON)
    outline_executor = OutlineProposalExecutor(outline_client)
    knowledge_executor = KnowledgeProposalExecutor(FakeProposalModelClient(KNOWLEDGE_SEMANTIC_JSON))
    before = _production_manifest(library)

    with _running_server(
        library,
        static_root,
        outline_executor=outline_executor,
        knowledge_executor=knowledge_executor,
    ) as server:
        cookie = _session_cookie(server)
        staged = _upload(
            server,
            cookie,
            kind="outline",
            command_id="formal-schema-upload",
            content=b"schema failure source",
        )
        result = _analyze(
            server,
            cookie,
            kind="outline",
            import_id=staged["import_id"],
            command_id="formal-schema-analyze",
            snapshot_token=staged["snapshot_token"],
        )

        assert result["state"] == "ANALYSIS_FAILED"
        assert result["last_error"]["code"] == "SEMANTIC_SCHEMA_INVALID"
        assert set(result["last_error"]) == {"code", "message", "details"}
        assert "SCHEMA_FAILURE_SENTINEL" not in json.dumps(result)

        query = "?kind=story&story_id=story-a&timeline_id=main"
        status, _, data = _request(
            server,
            "GET",
            f"/api/outline-imports/{staged['import_id']}{query}",
            headers={"Cookie": cookie},
        )
        assert status == 200
        assert json.loads(data)["last_error"]["code"] == "SEMANTIC_SCHEMA_INVALID"

    assert len(outline_client.calls) == 1
    assert _production_manifest(library) == before
