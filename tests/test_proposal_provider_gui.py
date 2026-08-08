from __future__ import annotations

import http.client
import json
import threading
from pathlib import Path

import pytest
import yaml

from novel_rag.gui_api import create_server
from novel_rag.gui_middleware import GuiApplicationService
from novel_rag.knowledge import KnowledgeScope
from novel_rag.proposal_execution.contracts import (
    ProposalExecutionFailure,
    ProviderProcessDiagnostics,
)
from novel_rag.proposal_execution.model_client import (
    DeepSeekProposalModelClient,
    RawModelResponse,
)
from novel_rag.scaffold import create_story


class _Runtime:
    def list(self, **_kwargs):
        return {"runtime_tasks": []}


def _library(tmp_path: Path) -> Path:
    root = tmp_path / "library"
    (root / "registry").mkdir(parents=True)
    (root / "registry/layout.yaml").write_text("layout_version: '2.0'\n", encoding="utf-8")
    (root / "registry/stories.yaml").write_text("stories: []\n", encoding="utf-8")
    (root / "shared/registry").mkdir(parents=True)
    (root / "shared/registry/module-defaults.yaml").write_text("modules: []\n", encoding="utf-8")
    (root / "shared/registry/version-map.yaml").write_text("versions: []\n", encoding="utf-8")
    create_story(root, story_id="story-a", title="Story A")
    return root


def _success(self: DeepSeekProposalModelClient, **request):
    return RawModelResponse(
        "{}",
        ProviderProcessDiagnostics(
            provider="deepseek",
            logical_model_profile=str(request["logical_profile"]),
            resolved_model=self.profile_models[str(request["logical_profile"])],
            call_id=str(request["call_id"]),
            http_status=200,
            duration_ms=1,
        ),
    )


def _failure(_self: DeepSeekProposalModelClient, **request):
    raise ProposalExecutionFailure(
        "PROVIDER_AUTH_FAILED",
        "provider failed",
        call_id=str(request["call_id"]),
        diagnostics=ProviderProcessDiagnostics(
            provider="deepseek",
            logical_model_profile="balanced",
            resolved_model="configured-model",
            call_id=str(request["call_id"]),
            http_status=401,
            provider_error_category="authentication",
        ),
    )


def test_missing_provider_status_is_explicit_and_redacted(tmp_path: Path):
    app = GuiApplicationService(_library(tmp_path), _Runtime())
    status = app.proposal_provider_status()
    assert status["configured"] is False
    assert status["api_key_configured"] is False
    assert status["persistence"] is False
    assert status["reason_code"] == "PROPOSAL_BACKEND_UNAVAILABLE"
    assert "api_key" not in status


def test_connection_failure_does_not_replace_current_binding(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(DeepSeekProposalModelClient, "complete", _success)
    app = GuiApplicationService(_library(tmp_path), _Runtime())
    assert app.configure_proposal_provider(api_key="old-secret", model="old-model", timeout_seconds=2)["ok"]
    old_outline = app.outlines.proposal_executor
    old_status = app.proposal_provider_status()

    monkeypatch.setattr(DeepSeekProposalModelClient, "complete", _failure)
    result = app.configure_proposal_provider(api_key="new-secret", model="new-model", timeout_seconds=2)
    assert result["ok"] is False and result["applied"] is False
    assert app.outlines.proposal_executor is old_outline
    assert app.proposal_provider_status() == old_status
    assert "new-secret" not in repr(result)


def test_custom_base_url_is_tested_and_bound(provider_server, monkeypatch):
    seen = {}

    def _capture(self: DeepSeekProposalModelClient, **request):
        seen["base_url"] = self.base_url
        return _success(self, **request)

    monkeypatch.setattr(DeepSeekProposalModelClient, "complete", _capture)
    status, _, headers = _request(provider_server, "GET", "/")
    assert status == 200
    cookie = headers["Set-Cookie"].split(";", 1)[0]
    body = json.dumps({
        "api_key": "custom-secret",
        "model": "custom-model",
        "timeout_seconds": 2,
        "base_url": "https://gateway.example/v1/",
    }).encode()
    common = {"Cookie": cookie, "Content-Type": "application/json"}
    origin = {"Origin": f"http://127.0.0.1:{provider_server.server_port}", "X-Requested-With": "NovelGUI"}

    status, data, _ = _request(
        provider_server,
        "POST",
        "/api/proposal-provider/test",
        headers={**common, **origin},
        body=body,
    )
    assert status == 200
    assert json.loads(data)["ok"] is True
    assert seen["base_url"] == "https://gateway.example/v1"

    status, data, _ = _request(
        provider_server,
        "POST",
        "/api/proposal-provider/configure",
        headers={**common, **origin},
        body=body,
    )
    assert status == 200
    configured = json.loads(data)
    assert configured["ok"] is True and configured["applied"] is True
    assert configured["status"]["base_url"] == "https://gateway.example/v1"
    assert configured["status"]["model"] == "custom-model"
    assert "custom-secret" not in data.decode()


def test_successful_configuration_hot_rebinds_existing_staged_imports(tmp_path: Path, monkeypatch):
    app = GuiApplicationService(_library(tmp_path), _Runtime())
    outline_staged = app.outlines.create_outline_upload(
        command_id="outline-stage",
        target_scope={"kind": "story", "story_id": "story-a", "timeline_id": "main"},
        original_filename="outline.md",
        media_type="text/markdown",
        content=b"outline source",
    )
    knowledge_staged = app.knowledge.core.create_upload(
        command_id="knowledge-stage",
        scope_kind="story",
        story_id="story-a",
        timeline_id="main",
        filename="notes.md",
        media_type="text/markdown",
        content=b"knowledge source",
    )
    before_outline = app.outlines.queries.get_outline_import_snapshot(
        outline_staged["import_id"], app.outlines.resolve_scope(outline_staged["target_scope"])
    )
    before_knowledge = app.knowledge.queries.get_import_snapshot(
        knowledge_staged["import_id"], KnowledgeScope("story", "story-a", "main")
    )
    assert before_outline["analysis_available"] is False
    assert before_outline["analysis_unavailable_reason"] == "PROPOSAL_BACKEND_UNAVAILABLE"
    assert before_knowledge["analysis_available"] is False

    monkeypatch.setattr(DeepSeekProposalModelClient, "complete", _success)
    result = app.configure_proposal_provider(api_key="configured-secret", model="gui-model", timeout_seconds=2)
    assert result["ok"] and result["applied"]
    after_outline = app.outlines.queries.get_outline_import_snapshot(
        outline_staged["import_id"], app.outlines.resolve_scope(outline_staged["target_scope"])
    )
    after_knowledge = app.knowledge.queries.get_import_snapshot(
        knowledge_staged["import_id"], KnowledgeScope("story", "story-a", "main")
    )
    assert after_outline["analysis_available"] is True
    assert after_outline["analysis_unavailable_reason"] is None
    assert after_knowledge["analysis_available"] is True
    assert app.proposal_provider_status()["api_key_configured"] is True
    assert "configured-secret" not in repr(app.proposal_provider_status())


@pytest.fixture()
def provider_server(tmp_path: Path):
    app = GuiApplicationService(_library(tmp_path), _Runtime())
    static_root = tmp_path / "static"
    static_root.mkdir()
    (static_root / "index.html").write_text("<html></html>", encoding="utf-8")
    server = create_server(host="127.0.0.1", port=0, app=app, static_root=static_root)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _request(server, method: str, path: str, *, headers=None, body=None):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
    connection.request(method, path, body=body, headers=headers or {})
    response = connection.getresponse()
    data = response.read()
    connection.close()
    return response.status, data, dict(response.getheaders())


def test_provider_mutations_use_origin_rules_and_safe_diagnostics(provider_server, monkeypatch):
    monkeypatch.setattr(DeepSeekProposalModelClient, "complete", _failure)
    status, _, headers = _request(provider_server, "GET", "/")
    assert status == 200
    cookie = headers["Set-Cookie"].split(";", 1)[0]
    body = json.dumps({"api_key": "http-secret", "model": "gui-model", "timeout_seconds": 2}).encode()
    common = {"Cookie": cookie, "Content-Type": "application/json"}
    status, _, _ = _request(provider_server, "POST", "/api/proposal-provider/test", headers=common, body=body)
    assert status == 403
    status, data, _ = _request(
        provider_server,
        "POST",
        "/api/proposal-provider/test",
        headers={**common, "Origin": f"http://127.0.0.1:{provider_server.server_port}", "X-Requested-With": "NovelGUI"},
        body=body,
    )
    assert status == 200
    payload = json.loads(data)
    assert payload["ok"] is False
    assert payload["code"] == "PROVIDER_AUTH_FAILED"
    assert "http-secret" not in data.decode()
    assert "SOURCE" not in data.decode()

    status, data, _ = _request(
        provider_server,
        "POST",
        "/api/proposal-provider/configure",
        headers={**common, "Origin": f"http://127.0.0.1:{provider_server.server_port}", "X-Requested-With": "NovelGUI"},
        body=body,
    )
    assert status == 200
    rejected = json.loads(data)
    assert rejected["ok"] is False and rejected["applied"] is False
    assert rejected["message"] == "Proposal provider connection test failed."
    assert "http-secret" not in data.decode()

    monkeypatch.setattr(DeepSeekProposalModelClient, "complete", _success)
    status, data, _ = _request(
        provider_server,
        "POST",
        "/api/proposal-provider/configure",
        headers={**common, "Origin": f"http://127.0.0.1:{provider_server.server_port}", "X-Requested-With": "NovelGUI"},
        body=body,
    )
    assert status == 200
    configured = json.loads(data)
    assert configured["ok"] is True and configured["applied"] is True
    assert configured["persistence"] is False
    assert "http-secret" not in data.decode()

    status, data, _ = _request(provider_server, "GET", "/api/proposal-provider/status", headers={"Cookie": cookie})
    assert status == 200
    assert json.loads(data)["api_key_configured"] is True
    assert "http-secret" not in data.decode()
