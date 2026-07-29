from __future__ import annotations

import http.client
import threading
from pathlib import Path

import pytest
import yaml

from novel_rag.gui_api import create_server
from novel_rag.gui_middleware import GuiApplicationService
from novel_rag.runtime import RuntimeStore


class ReadOnlyRuntime:
    def __init__(self, library: Path) -> None:
        self.store = RuntimeStore(library)

    def list(self, *, story_id=None, status=None):
        return {"runtime_tasks": self.store.list_tasks(story_id=story_id, status=status)}


@pytest.fixture()
def gui_server(tmp_path):
    library = tmp_path / "library"
    (library / "registry").mkdir(parents=True)
    (library / "registry" / "stories.yaml").write_text(
        yaml.safe_dump({"stories": [{"story_id": "story-a", "title": "Story A", "primary_timeline": "main"}]}),
        encoding="utf-8",
    )
    registry = library / "stories" / "story-a" / "registry"
    registry.mkdir(parents=True)
    (registry / "timelines.yaml").write_text(
        yaml.safe_dump({"timelines": [{"story_id": "story-a", "timeline_id": "main"}]}),
        encoding="utf-8",
    )
    static = tmp_path / "dist"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html><title>Novel GUI</title>", encoding="utf-8")
    app = GuiApplicationService(library, ReadOnlyRuntime(library))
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


def test_spa_fallback_does_not_allow_path_traversal(gui_server):
    status, _, _ = _request(gui_server, "GET", "/../../outside.txt")
    assert status == 404

