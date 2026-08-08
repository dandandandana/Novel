from __future__ import annotations

import http.client
import hashlib
import json
import threading
from pathlib import Path

import pytest
import yaml

from novel_rag.gui_api import create_server
from novel_rag.gui_middleware import GuiApplicationService
from novel_rag.documents import RagDocument
from novel_rag.index import rebuild_scope_index_atomically
from novel_rag.proposal_execution.knowledge_executor import KnowledgeProposalExecutor
from novel_rag.proposal_execution.model_client import FakeProposalModelClient
from novel_rag.proposal_execution.outline_executor import OutlineProposalExecutor
from novel_rag.runtime import RuntimeStore
from novel_rag.scaffold import create_story


class ReadOnlyRuntime:
    def __init__(self, library: Path) -> None:
        self.store = RuntimeStore(library)

    def list(self, *, story_id=None, status=None):
        return {"runtime_tasks": self.store.list_tasks(story_id=story_id, status=status)}


def _outline_executor() -> OutlineProposalExecutor:
    return OutlineProposalExecutor(FakeProposalModelClient(json.dumps({
        "schema_version": "outline-semantic-v0.1",
        "documents": [{
            "temporary_key": "api-chapter",
            "level": "chapter",
            "title": "API Outline",
            "content": "API_OUTLINE_SENTINEL",
            "parent_temporary_key": None,
            "suggested_coordinate": {"volume": 1, "chapter": 1},
        }],
    }, ensure_ascii=False)))


def _knowledge_executor() -> KnowledgeProposalExecutor:
    return KnowledgeProposalExecutor(FakeProposalModelClient(json.dumps({
        "schema_version": "knowledge-semantic-v0.1",
        "documents": [{
            "temporary_key": "api-reference",
            "title": "API Reference",
            "knowledge_kind": "character_reference",
            "entity": "character",
            "content": "API_KNOWLEDGE_SENTINEL",
            "tags": [],
            "suggested_dependencies": [],
            "semantic_conflict_advisory": None,
        }],
    }, ensure_ascii=False)))


@pytest.fixture()
def gui_server(tmp_path):
    library = tmp_path / "library"
    (library / "registry").mkdir(parents=True)
    (library / "registry/layout.yaml").write_text(yaml.safe_dump({"layout_version": "2.0"}), encoding="utf-8")
    (library / "registry/stories.yaml").write_text(yaml.safe_dump({"stories": []}), encoding="utf-8")
    (library / "shared/registry").mkdir(parents=True)
    (library / "shared/registry/module-defaults.yaml").write_text(yaml.safe_dump({"modules": []}), encoding="utf-8")
    (library / "shared/registry/version-map.yaml").write_text(yaml.safe_dump({"versions": []}), encoding="utf-8")
    create_story(library, story_id="story-a", title="Story A")
    static = tmp_path / "dist"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html><title>Novel GUI</title>", encoding="utf-8")
    app = GuiApplicationService(
        library,
        ReadOnlyRuntime(library),
        outline_proposal_executor=_outline_executor(),
        knowledge_proposal_executor=_knowledge_executor(),
    )
    server = create_server(host="127.0.0.1", port=0, app=app, static_root=static)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _request(server, method, path, *, headers=None, body=None):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
    connection.request(method, path, body=body, headers=headers or {})
    response = connection.getresponse()
    data = response.read()
    result = response.status, dict(response.getheaders()), data
    connection.close()
    return result


def _multipart(fields, *, filename="notes.md", media_type="text/markdown", content=b"API_UPLOAD_SENTINEL"):
    boundary = "----NovelUploadBoundary"
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.extend([
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode(),
            str(value).encode("utf-8"),
            b"\r\n",
        ])
    chunks.extend([
        f"--{boundary}\r\n".encode(),
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'.encode(),
        f"Content-Type: {media_type}\r\n\r\n".encode(),
        content,
        b"\r\n",
        f"--{boundary}--\r\n".encode(),
    ])
    return boundary, b"".join(chunks)


def _mutation_headers(server, cookie, content_type, body):
    return {
        "Cookie": cookie,
        "Origin": f"http://127.0.0.1:{server.server_port}",
        "X-Requested-With": "NovelGUI",
        "Content-Type": content_type,
        "Content-Length": str(len(body)),
    }


def _post_json(server, cookie, path, value):
    body = json.dumps(value, ensure_ascii=False).encode("utf-8")
    headers = _mutation_headers(server, cookie, "application/json", body)
    return _request(server, "POST", path, headers=headers, body=body)


def _tree_fingerprint(root: Path) -> list[tuple[str, int, str]]:
    return [
        (path.relative_to(root).as_posix(), path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest())
        for path in sorted(root.rglob("*")) if path.is_file()
    ]


def test_server_refuses_non_loopback_binding(tmp_path):
    with pytest.raises(ValueError, match="loopback"):
        create_server(host="0.0.0.0", port=0, app=object(), static_root=tmp_path)


def test_static_shell_sets_http_only_same_site_session(gui_server):
    status, headers, data = _request(gui_server, "GET", "/")
    assert status == 200
    assert b"Novel GUI" in data
    assert "HttpOnly" in headers["Set-Cookie"]
    assert "SameSite=Strict" in headers["Set-Cookie"]
    assert headers["X-Frame-Options"] == "DENY"


def test_api_requires_local_session_and_bookshelf_uses_it(gui_server):
    assert _request(gui_server, "GET", "/api/books")[0] == 403
    _, headers, _ = _request(gui_server, "GET", "/")
    cookie = headers["Set-Cookie"].split(";", 1)[0]
    status, _, data = _request(gui_server, "GET", "/api/books", headers={"Cookie": cookie})
    assert status == 200
    assert b"story-a" in data


def test_mutation_requires_origin_and_requested_with_header(gui_server):
    _, headers, _ = _request(gui_server, "GET", "/")
    cookie = headers["Set-Cookie"].split(";", 1)[0]
    status, _, _ = _request(
        gui_server,
        "POST",
        "/api/commands/resume_task",
        headers={"Cookie": cookie, "Content-Type": "application/json", "Content-Length": "2"},
        body="{}",
    )
    assert status == 403


def test_start_chapter_route_requires_token_and_rejects_client_binding(gui_server, monkeypatch):
    calls = []
    monkeypatch.setattr(gui_server.app.commands, "start_chapter", lambda **kwargs: calls.append(kwargs) or {"accepted": True})
    _, headers, _ = _request(gui_server, "GET", "/")
    cookie = headers["Set-Cookie"].split(";", 1)[0]
    request = {
        "command_id": "start-1",
        "story_id": "story-a",
        "timeline_id": "main",
        "volume": 1,
        "chapter": 2,
        "expected_outline_snapshot_token": "outline-a",
        "task_id": "task-1",
    }

    assert _post_json(gui_server, cookie, "/api/commands/start_chapter", request)[0] == 202
    assert calls == [{**request, "scene": None}]
    assert _post_json(gui_server, cookie, "/api/commands/start_chapter", {
        key: value for key, value in request.items() if key != "expected_outline_snapshot_token"
    })[0] == 400
    assert _post_json(gui_server, cookie, "/api/commands/start_chapter", {
        **request, "outline_binding": {"outline_snapshot_token": "client-controlled"}
    })[0] == 400
    assert calls == [{**request, "scene": None}]


def test_spa_fallback_does_not_allow_path_traversal(gui_server):
    status, _, _ = _request(gui_server, "GET", "/../../outside.txt")
    assert status == 404


def test_project_creation_and_receipt_routes(gui_server):
    _, headers, _ = _request(gui_server, "GET", "/")
    cookie = headers["Set-Cookie"].split(";", 1)[0]
    body = json.dumps({
        "command_id": "api-create-1",
        "project": {"title": "API Story", "story_id": "api-story", "initial_timeline_id": "main"},
    })
    request_headers = {
        "Cookie": cookie,
        "Origin": f"http://127.0.0.1:{gui_server.server_port}",
        "X-Requested-With": "NovelGUI",
        "Content-Type": "application/json",
        "Content-Length": str(len(body.encode("utf-8"))),
    }
    status, _, data = _request(gui_server, "POST", "/api/projects", headers=request_headers, body=body)
    assert status == 202
    created = json.loads(data)
    assert created["state"] == "READY"

    status, _, data = _request(
        gui_server, "GET", f"/api/project-initializations/{created['initialization_id']}", headers={"Cookie": cookie}
    )
    assert status == 200
    assert json.loads(data)["story_id"] == "api-story"

    status, _, data = _request(gui_server, "POST", "/api/projects", headers=request_headers, body=body)
    assert status == 202
    assert json.loads(data)["initialization_id"] == created["initialization_id"]

    retry_body = "{}"
    retry_headers = {**request_headers, "Content-Length": str(len(retry_body))}
    status, _, data = _request(
        gui_server,
        "POST",
        f"/api/project-initializations/{created['initialization_id']}/retry",
        headers=retry_headers,
        body=retry_body,
    )
    assert status == 202
    assert json.loads(data)["state"] == "READY"

    conflicting = json.dumps({
        "command_id": "api-create-1",
        "project": {"title": "Changed", "story_id": "api-story", "initial_timeline_id": "main"},
    })
    conflict_headers = {**request_headers, "Content-Length": str(len(conflicting.encode("utf-8")))}
    status, _, data = _request(gui_server, "POST", "/api/projects", headers=conflict_headers, body=conflicting)
    assert status == 400
    assert json.loads(data)["error"]["code"] == "COMMAND_ID_REUSE_CONFLICT"

    invalid = json.dumps({"command_id": "invalid"})
    invalid_headers = {**request_headers, "Content-Length": str(len(invalid.encode("utf-8")))}
    status, _, data = _request(gui_server, "POST", "/api/projects", headers=invalid_headers, body=invalid)
    assert status == 400
    assert json.loads(data)["error"]["code"] == "PROJECT_ID_INVALID"


def test_multipart_upload_route_is_bounded_safe_and_idempotent(gui_server):
    _, headers, _ = _request(gui_server, "GET", "/")
    cookie = headers["Set-Cookie"].split(";", 1)[0]
    fields = {
        "command_id": "api-upload-1",
        "scope_kind": "story",
        "story_id": "story-a",
        "timeline_id": "main",
        "upload_intent": "outline_import",
    }
    boundary, body = _multipart(fields)
    request_headers = _mutation_headers(gui_server, cookie, f"multipart/form-data; boundary={boundary}", body)

    status, _, data = _request(gui_server, "POST", "/api/uploads", headers=request_headers, body=body)
    assert status == 201
    receipt = json.loads(data)
    assert receipt["upload_intent"] == "outline_import"
    assert receipt["target_scope"]["story_id"] == "story-a"
    assert "path" not in json.dumps(receipt).lower()

    status, _, data = _request(gui_server, "POST", "/api/uploads", headers=request_headers, body=body)
    assert status == 201
    assert json.loads(data) == receipt

    _, changed = _multipart(fields, content=b"different")
    changed_headers = _mutation_headers(gui_server, cookie, f"multipart/form-data; boundary={boundary}", changed)
    status, _, data = _request(gui_server, "POST", "/api/uploads", headers=changed_headers, body=changed)
    assert status == 409
    assert json.loads(data)["error"]["code"] == "COMMAND_ID_REUSE_CONFLICT"


def test_multipart_upload_rejects_invalid_scope_oversize_and_unsafe_filename(gui_server):
    _, headers, _ = _request(gui_server, "GET", "/")
    cookie = headers["Set-Cookie"].split(";", 1)[0]
    base = {
        "command_id": "api-upload-invalid",
        "scope_kind": "story",
        "story_id": "missing-story",
        "timeline_id": "main",
        "upload_intent": "knowledge_import",
    }
    boundary, body = _multipart(base)
    request_headers = _mutation_headers(gui_server, cookie, f"multipart/form-data; boundary={boundary}", body)
    status, _, data = _request(gui_server, "POST", "/api/uploads", headers=request_headers, body=body)
    assert status == 400
    assert json.loads(data)["error"]["code"] == "UPLOAD_SCOPE_INVALID"

    safe = {**base, "command_id": "unsafe-name", "story_id": "story-a"}
    boundary, body = _multipart(safe, filename="../evil.md")
    request_headers = _mutation_headers(gui_server, cookie, f"multipart/form-data; boundary={boundary}", body)
    status, _, data = _request(gui_server, "POST", "/api/uploads", headers=request_headers, body=body)
    assert status == 400
    assert json.loads(data)["error"]["code"] == "UPLOAD_FILENAME_INVALID"

    boundary, body = _multipart({**safe, "command_id": "too-large"}, content=b"x" * (4 * 1024 * 1024 + 1))
    request_headers = _mutation_headers(gui_server, cookie, f"multipart/form-data; boundary={boundary}", body)
    status, _, data = _request(gui_server, "POST", "/api/uploads", headers=request_headers, body=body)
    assert status == 400
    assert json.loads(data)["error"]["code"] == "UPLOAD_TOO_LARGE"


def test_outline_gui_routes_preserve_exact_plan_and_hide_storage_paths(gui_server):
    _, headers, _ = _request(gui_server, "GET", "/")
    cookie = headers["Set-Cookie"].split(";", 1)[0]
    fields = {
        "command_id": "outline-api-upload",
        "scope_kind": "story",
        "story_id": "story-a",
        "timeline_id": "main",
        "upload_intent": "knowledge_import",  # domain route must still bind outline_import
    }
    boundary, body = _multipart(fields, filename="outline.md", content=b"raw outline")
    request_headers = _mutation_headers(gui_server, cookie, f"multipart/form-data; boundary={boundary}", body)
    status, _, data = _request(gui_server, "POST", "/api/outline-imports", headers=request_headers, body=body)
    assert status == 201
    staged = json.loads(data)
    assert staged["state"] == "STAGED"
    assert "path" not in json.dumps(staged).lower()

    scope = {"target_scope": {"kind": "story", "story_id": "story-a", "timeline_id": "main"}}
    status, _, data = _post_json(
        gui_server, cookie, f"/api/outline-imports/{staged['import_id']}/analyze",
        {**scope, "command_id": "outline-api-analyze", "expected_snapshot_token": staged["snapshot_token"]},
    )
    assert status == 202 and json.loads(data)["state"] == "PROPOSAL_READY"
    status, _, data = _post_json(
        gui_server, cookie, f"/api/outline-imports/{staged['import_id']}/validate",
        {**scope, "command_id": "outline-api-validate"},
    )
    ready = json.loads(data)
    assert status == 202 and ready["state"] == "READY_FOR_CONFIRMATION"

    query = "?kind=story&story_id=story-a&timeline_id=main"
    status, _, data = _request(
        gui_server, "GET", f"/api/outline-imports/{staged['import_id']}/preview{query}", headers={"Cookie": cookie},
    )
    preview = json.loads(data)
    assert status == 200
    assert preview["documents"][0]["operation"] == "created"
    serialized = json.dumps(preview).lower()
    assert "target_files" not in serialized and "database" not in serialized
    assert str(gui_server.app.outlines.library_root).lower() not in serialized

    documents = [{
        "proposal_document_id": row["proposal_document_id"],
        "normalized_document_sha256": row["normalized_document_sha256"],
    } for row in preview["documents"]]
    status, _, data = _post_json(
        gui_server, cookie, f"/api/outline-imports/{staged['import_id']}/confirm",
        {
            **scope,
            "command_id": "outline-api-confirm",
            "expected_snapshot_token": ready["snapshot_token"],
            "approved_plan_sha256": preview["outline_import_plan_sha256"],
            "documents": documents,
        },
    )
    assert status == 202 and json.loads(data)["state"] == "VERIFIED"
    status, _, data = _request(
        gui_server, "GET", f"/api/outline-imports/{staged['import_id']}/result{query}", headers={"Cookie": cookie},
    )
    assert status == 200 and json.loads(data)["status"] == "passed"


def test_outline_gui_rejects_unsafe_upload_and_approve_latest_route(gui_server):
    _, headers, _ = _request(gui_server, "GET", "/")
    cookie = headers["Set-Cookie"].split(";", 1)[0]
    fields = {
        "command_id": "outline-unsafe",
        "scope_kind": "story",
        "story_id": "story-a",
        "timeline_id": "main",
        "upload_intent": "outline_import",
    }
    boundary, body = _multipart(fields, filename="../evil.md")
    request_headers = _mutation_headers(gui_server, cookie, f"multipart/form-data; boundary={boundary}", body)
    status, _, data = _request(gui_server, "POST", "/api/outline-imports", headers=request_headers, body=body)
    assert status == 400 and json.loads(data)["error"]["code"] == "UPLOAD_FILENAME_INVALID"
    status, _, _ = _post_json(gui_server, cookie, "/api/outline-imports/example/confirm-latest", {})
    assert status == 400


def test_knowledge_gui_command_query_and_reference_publish_bridge(gui_server):
    _, headers, _ = _request(gui_server, "GET", "/")
    cookie = headers["Set-Cookie"].split(";", 1)[0]
    fields = {
        "command_id": "knowledge-api-upload",
        "scope_kind": "story",
        "story_id": "story-a",
        "timeline_id": "main",
        "upload_intent": "outline_import",  # domain route must still bind knowledge_import
    }
    boundary, body = _multipart(fields, filename="notes.md", content=b"knowledge source")
    request_headers = _mutation_headers(gui_server, cookie, f"multipart/form-data; boundary={boundary}", body)
    status, _, data = _request(gui_server, "POST", "/api/knowledge-imports", headers=request_headers, body=body)
    assert status == 201
    staged = json.loads(data)
    assert staged["state"] == "STAGED"
    assert staged["upload"]["intake_receipt"]["upload_intent"] == "knowledge_import"

    scope = {"target_scope": {"kind": "story", "story_id": "story-a", "timeline_id": "main"}}
    status, _, data = _post_json(
        gui_server, cookie, f"/api/knowledge-imports/{staged['import_id']}/analyze",
        {**scope, "command_id": "knowledge-api-analyze", "expected_snapshot_token": staged["snapshot_token"]},
    )
    assert status == 202 and json.loads(data)["state"] == "PROPOSAL_READY"
    status, _, data = _post_json(
        gui_server, cookie, f"/api/knowledge-imports/{staged['import_id']}/validate",
        {**scope, "command_id": "knowledge-api-validate"},
    )
    ready = json.loads(data)
    assert status == 202 and ready["state"] == "READY_FOR_CONFIRMATION"
    query = "?kind=story&story_id=story-a&timeline_id=main"
    status, _, data = _request(
        gui_server, "GET", f"/api/knowledge-imports/{staged['import_id']}/preview{query}", headers={"Cookie": cookie},
    )
    preview = json.loads(data)
    assert status == 200
    status, _, data = _request(
        gui_server, "GET", f"/api/knowledge-imports/{staged['import_id']}/validation{query}", headers={"Cookie": cookie},
    )
    validation = json.loads(data)
    assert status == 200 and validation["status"] == "passed" and validation["errors"] == []
    status, _, data = _request(
        gui_server, "GET", f"/api/knowledge-imports/{staged['import_id']}/proposal{query}", headers={"Cookie": cookie},
    )
    proposal_view = json.loads(data)
    assert status == 200
    assert {row["knowledge_kind"] for row in proposal_view["knowledge_kind_options"]} >= {
        "character_reference", "canon_change", "style_material",
    }
    documents = [{
        "proposal_document_id": row["proposal_document_id"],
        "normalized_document_sha256": row["normalized_document_sha256"],
    } for row in preview["documents"]]

    status, _, data = _post_json(
        gui_server, cookie, f"/api/knowledge-imports/{staged['import_id']}/confirm-reference",
        {
            **scope,
            "command_id": "knowledge-api-stale-snapshot",
            "expected_snapshot_token": "stale",
            "approved_plan_sha256": preview["import_plan_sha256"],
            "documents": documents,
        },
    )
    assert status == 409 and json.loads(data)["error"]["code"] == "KNOWLEDGE_SNAPSHOT_STALE"
    wrong_documents = [dict(row) for row in documents]
    wrong_documents[0]["normalized_document_sha256"] = "bad"
    status, _, data = _post_json(
        gui_server, cookie, f"/api/knowledge-imports/{staged['import_id']}/confirm-reference",
        {
            **scope,
            "command_id": "knowledge-api-wrong-document",
            "expected_snapshot_token": ready["snapshot_token"],
            "approved_plan_sha256": preview["import_plan_sha256"],
            "documents": wrong_documents,
        },
    )
    assert status == 409 and json.loads(data)["error"]["code"] == "KNOWLEDGE_APPROVAL_STALE"

    status, _, data = _post_json(
        gui_server, cookie, f"/api/knowledge-imports/{staged['import_id']}/confirm-reference",
        {
            **scope,
            "command_id": "knowledge-api-wrong-plan",
            "expected_snapshot_token": ready["snapshot_token"],
            "approved_plan_sha256": "bad",
            "documents": documents,
        },
    )
    assert status == 409 and json.loads(data)["error"]["code"] == "KNOWLEDGE_APPROVAL_STALE"
    status, _, data = _post_json(
        gui_server, cookie, f"/api/knowledge-imports/{staged['import_id']}/confirm-reference",
        {
            **scope,
            "command_id": "knowledge-api-confirm",
            "expected_snapshot_token": ready["snapshot_token"],
            "approved_plan_sha256": preview["import_plan_sha256"],
            "documents": documents,
        },
    )
    assert status == 202 and json.loads(data)["state"] == "VERIFIED"

    before_queries = _tree_fingerprint(gui_server.app.knowledge.core.library_root)
    for suffix in ("", "/proposal", "/validation", "/preview", "/result"):
        status, _, data = _request(
            gui_server, "GET", f"/api/knowledge-imports/{staged['import_id']}{suffix}{query}", headers={"Cookie": cookie},
        )
        assert status == 200
        assert str(gui_server.app.knowledge.core.library_root) not in data.decode("utf-8")
    status, _, data = _request(gui_server, "GET", f"/api/knowledge-imports{query}", headers={"Cookie": cookie})
    assert status == 200 and len(json.loads(data)["imports"]) == 1
    status, _, data = _request(gui_server, "GET", f"/api/knowledge/library{query}", headers={"Cookie": cookie})
    library = json.loads(data)["documents"]
    assert status == 200 and library[0]["document_id"]
    status, _, data = _request(
        gui_server, "GET", f"/api/knowledge/documents/{library[0]['document_id']}{query}", headers={"Cookie": cookie},
    )
    assert status == 200 and "API_KNOWLEDGE_SENTINEL" in data.decode("utf-8")
    assert _tree_fingerprint(gui_server.app.knowledge.core.library_root) == before_queries


def test_knowledge_gui_proposal_edit_cancel_and_exact_canon_approval(gui_server):
    _, headers, _ = _request(gui_server, "GET", "/")
    cookie = headers["Set-Cookie"].split(";", 1)[0]
    scope = {"target_scope": {"kind": "story", "story_id": "story-a", "timeline_id": "main"}}

    def upload(command):
        fields = {
            "command_id": command, "scope_kind": "story", "story_id": "story-a",
            "timeline_id": "main", "upload_intent": "knowledge_import",
        }
        boundary, body = _multipart(fields, filename=f"{command}.md", content=command.encode())
        request_headers = _mutation_headers(gui_server, cookie, f"multipart/form-data; boundary={boundary}", body)
        status, _, data = _request(gui_server, "POST", "/api/knowledge-imports", headers=request_headers, body=body)
        assert status == 201
        return json.loads(data)

    cancelled = upload("cancel-upload")
    status, _, data = _post_json(
        gui_server, cookie, f"/api/knowledge-imports/{cancelled['import_id']}/cancel",
        {**scope, "command_id": "cancel-command"},
    )
    assert status == 202 and json.loads(data)["state"] == "CANCELLED"

    staged = upload("canon-upload")
    _, _, data = _post_json(
        gui_server, cookie, f"/api/knowledge-imports/{staged['import_id']}/analyze",
        {**scope, "command_id": "canon-analyze", "expected_snapshot_token": staged["snapshot_token"]},
    )
    analyzed = json.loads(data)
    query = "?kind=story&story_id=story-a&timeline_id=main"
    _, _, data = _request(
        gui_server, "GET", f"/api/knowledge-imports/{staged['import_id']}/proposal{query}", headers={"Cookie": cookie},
    )
    proposal = json.loads(data)
    row = proposal["documents"][0]
    row.update({
        "knowledge_kind": "canon_change",
        "proposed_document_type": "canon",
        "document_key_intention": "canon-character-api",
        "normalized_content": "API_CANON_SENTINEL",
        "retrieval_queries": ["API_CANON_SENTINEL"],
    })
    status, _, data = _post_json(
        gui_server, cookie, f"/api/knowledge-imports/{staged['import_id']}/proposal",
        {
            **scope,
            "command_id": "canon-edit",
            "expected_snapshot_token": analyzed["snapshot_token"],
            "documents": [{
                key: item[key]
                for key in (
                    "proposal_document_id", "title", "knowledge_kind", "entity",
                    "normalized_content", "document_key_intention", "version_intention",
                    "retrieval_queries", "included",
                )
            } for item in proposal["documents"]],
        },
    )
    assert status == 202 and json.loads(data)["state"] == "PROPOSAL_READY"
    status, _, data = _post_json(
        gui_server, cookie, f"/api/knowledge-imports/{staged['import_id']}/validate",
        {**scope, "command_id": "canon-validate"},
    )
    ready = json.loads(data)
    assert ready["state"] == "READY_FOR_CONFIRMATION", ready
    _, _, data = _request(
        gui_server, "GET", f"/api/knowledge-imports/{staged['import_id']}/preview{query}", headers={"Cookie": cookie},
    )
    preview = json.loads(data)
    docs = [{
        "proposal_document_id": row["proposal_document_id"],
        "normalized_document_sha256": row["normalized_document_sha256"],
    } for row in preview["documents"]]
    status, _, data = _post_json(
        gui_server, cookie, f"/api/knowledge-imports/{staged['import_id']}/approve",
        {
            **scope, "command_id": "canon-approve", "expected_snapshot_token": ready["snapshot_token"],
            "approved_plan_sha256": preview["import_plan_sha256"], "documents": docs,
        },
    )
    assert status == 202 and json.loads(data)["state"] == "VERIFIED"
    status, _, _ = _post_json(
        gui_server, cookie, f"/api/knowledge-imports/{staged['import_id']}/approve-latest", scope,
    )
    assert status == 400


def test_knowledge_gui_split_uses_server_owned_document_identity(gui_server):
    _, headers, _ = _request(gui_server, "GET", "/")
    cookie = headers["Set-Cookie"].split(";", 1)[0]
    scope = {"target_scope": {"kind": "story", "story_id": "story-a", "timeline_id": "main"}}
    fields = {
        "command_id": "split-upload",
        "scope_kind": "story",
        "story_id": "story-a",
        "timeline_id": "main",
        "upload_intent": "knowledge_import",
    }
    boundary, body = _multipart(fields, filename="split.md", content=b"split source")
    request_headers = _mutation_headers(gui_server, cookie, f"multipart/form-data; boundary={boundary}", body)
    status, _, data = _request(gui_server, "POST", "/api/knowledge-imports", headers=request_headers, body=body)
    assert status == 201
    staged = json.loads(data)
    _, _, data = _post_json(
        gui_server,
        cookie,
        f"/api/knowledge-imports/{staged['import_id']}/analyze",
        {**scope, "command_id": "split-analyze", "expected_snapshot_token": staged["snapshot_token"]},
    )
    analyzed = json.loads(data)
    query = "?kind=story&story_id=story-a&timeline_id=main"
    _, _, data = _request(
        gui_server,
        "GET",
        f"/api/knowledge-imports/{staged['import_id']}/proposal{query}",
        headers={"Cookie": cookie},
    )
    before = json.loads(data)
    original = before["documents"][0]
    request = {
        **scope,
        "command_id": "split-command",
        "expected_snapshot_token": analyzed["snapshot_token"],
        "proposal_document_id": original["proposal_document_id"],
        "split_offset": 4,
    }
    status, _, data = _post_json(
        gui_server,
        cookie,
        f"/api/knowledge-imports/{staged['import_id']}/split",
        request,
    )
    assert status == 202
    split = json.loads(data)
    assert split["state"] == "PROPOSAL_READY"
    assert "split_proposal_document" in split["capabilities"]

    _, _, data = _request(
        gui_server,
        "GET",
        f"/api/knowledge-imports/{staged['import_id']}/proposal{query}",
        headers={"Cookie": cookie},
    )
    after = json.loads(data)
    assert len(after["documents"]) == 2
    assert after["documents"][0]["proposal_document_id"] == original["proposal_document_id"]
    assert after["documents"][1]["proposal_document_id"].startswith("knowledge-")
    assert "".join(row["normalized_content"] for row in after["documents"]) == original["normalized_content"]

    status, _, data = _post_json(
        gui_server,
        cookie,
        f"/api/knowledge-imports/{staged['import_id']}/split",
        request,
    )
    assert status == 202 and json.loads(data) == split


def test_knowledge_retrieval_test_route_is_scope_bound_and_read_only(gui_server):
    rebuild_scope_index_atomically(
        gui_server.app.knowledge.core.index_root,
        [RagDocument(
            gui_server.app.knowledge.core.library_root / "fixture.yaml",
            {
                "document_id": "retrieval-v1",
                "story_id": "story-a",
                "timeline_id": "main",
                "document_type": "reference",
                "title": "Retrieval fixture",
                "status": "active",
                "version": "1.0",
            },
            {"knowledge": {"content": "GUI_RETRIEVAL_SENTINEL"}},
        )],
        story_id="story-a",
    )
    _, headers, _ = _request(gui_server, "GET", "/")
    cookie = headers["Set-Cookie"].split(";", 1)[0]
    query = "?kind=story&story_id=story-a&timeline_id=main&query=GUI_RETRIEVAL_SENTINEL"
    status, _, data = _request(gui_server, "GET", f"/api/knowledge/retrieval-test{query}", headers={"Cookie": cookie})
    payload = json.loads(data)
    assert status == 200
    assert payload["scope"] == {"kind": "story", "story_id": "story-a", "timeline_id": "main"}
    assert payload["results"][0]["document_id"] == "retrieval-v1"
    assert "source_file" not in json.dumps(payload)

    status, _, data = _request(
        gui_server,
        "GET",
        "/api/knowledge/retrieval-test?kind=story&story_id=story-a&timeline_id=main&query=",
        headers={"Cookie": cookie},
    )
    assert status == 400 and json.loads(data)["error"]["code"] == "KNOWLEDGE_QUERY_REQUIRED"

    status, _, data = _request(
        gui_server,
        "GET",
        "/api/knowledge/retrieval-test?kind=story&story_id=story-a&timeline_id=other&query=GUI_RETRIEVAL_SENTINEL",
        headers={"Cookie": cookie},
    )
    assert status == 400 and json.loads(data)["error"]["code"] == "KNOWLEDGE_SCOPE_INVALID"

def test_knowledge_error_presenter_carries_conflict_details():
    """The HTTP presenter must surface the concrete conflict list instead of a generic failure."""
    from novel_rag.gui_api.server import GuiRequestHandler
    from novel_rag.knowledge.errors import KnowledgeError

    exc = KnowledgeError(
        "KNOWLEDGE_STRUCTURAL_CONFLICT",
        "存在阻塞性结构冲突，请先处理预览中的冲突项",
        details={"structural_conflicts": [
            {"proposal_document_id": "style-rule-1", "kind": "schema",
             "message": "文档 style-rule-1 未通过结构校验：rule 必须包含 metadata.module_type"},
        ]},
    )
    presented = GuiRequestHandler._knowledge_error(exc)
    assert presented["code"] == "KNOWLEDGE_STRUCTURAL_CONFLICT"
    assert presented["message"] == "存在阻塞性结构冲突，请先处理预览中的冲突项"
    assert presented["details"]["structural_conflicts"][0]["proposal_document_id"] == "style-rule-1"

    stale = GuiRequestHandler._knowledge_error(KnowledgeError("KNOWLEDGE_SNAPSHOT_STALE", "Import snapshot 已变化"))
    assert stale["details"] == {}

    unavailable = GuiRequestHandler._knowledge_error(KnowledgeError("KNOWLEDGE_EXECUTOR_UNAVAILABLE", "no provider"))
    assert unavailable["code"] == "PROPOSAL_BACKEND_UNAVAILABLE"
