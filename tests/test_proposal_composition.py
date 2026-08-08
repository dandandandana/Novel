from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from novel_rag.gui_middleware import GuiApplicationService
from novel_rag.proposal_execution.config import (
    DEEPSEEK_BASE_URL,
    PROPOSAL_BACKEND_UNAVAILABLE,
    ProposalProviderConfig,
)
from novel_rag.proposal_execution.knowledge_executor import KnowledgeProposalExecutor
from novel_rag.proposal_execution.outline_executor import OutlineProposalExecutor


class _Runtime:
    def list(self, *, story_id=None, status=None):
        return {"runtime_tasks": []}


def _library(tmp_path: Path) -> Path:
    root = tmp_path / "library"
    (root / "registry").mkdir(parents=True)
    (root / "registry/layout.yaml").write_text("layout_version: '2.0'\n", encoding="utf-8")
    (root / "registry/stories.yaml").write_text("stories: []\n", encoding="utf-8")
    (root / "shared/registry").mkdir(parents=True)
    (root / "shared/registry/module-defaults.yaml").write_text("modules: []\n", encoding="utf-8")
    (root / "shared/registry/version-map.yaml").write_text("versions: []\n", encoding="utf-8")
    return root


def test_knowledge_service_and_proposal_config_are_import_order_independent():
    repository = Path(__file__).resolve().parents[1]
    script = (
        "import importlib, sys\n"
        "for name in ORDER:\n"
        "    importlib.import_module(name)\n"
        "assert 'novel_rag.proposal_execution.knowledge_executor' not in sys.modules\n"
    )
    for order in (
        ("novel_rag.knowledge.service", "novel_rag.proposal_execution.config"),
        ("novel_rag.proposal_execution.config", "novel_rag.knowledge.service"),
    ):
        result = subprocess.run(
            [sys.executable, "-c", f"ORDER = {order!r}\n{script}"],
            cwd=repository,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr


def test_missing_key_starts_gui_with_semantic_capabilities_closed(tmp_path, monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_BASE_URL", raising=False)
    app = GuiApplicationService(_library(tmp_path), _Runtime())

    assert app.outlines.proposal_executor is None
    assert app.knowledge.core.proposal_executor is None
    assert app.proposal_provider_status()["reason_code"] == PROPOSAL_BACKEND_UNAVAILABLE


def test_valid_config_composes_the_two_formal_domain_executors(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "composition-secret")
    app = GuiApplicationService(_library(tmp_path), _Runtime())

    assert isinstance(app.outlines.proposal_executor, OutlineProposalExecutor)
    assert isinstance(app.knowledge.core.proposal_executor, KnowledgeProposalExecutor)
    status = app.proposal_provider_status()
    assert status["provider"] == "deepseek"
    assert status["base_url"] == DEEPSEEK_BASE_URL
    assert status["models"] == {
        "deep": "deepseek-v4-flash",
        "balanced": "deepseek-v4-flash",
        "fast": "deepseek-v4-flash",
    }
    assert "composition-secret" not in repr(app.proposal_provider_config)
    assert "composition-secret" not in repr(status)


def test_invalid_endpoint_is_fail_closed_without_echoing_override(tmp_path, monkeypatch):
    secret = "secret-in-invalid-endpoint-test"
    monkeypatch.setenv("DEEPSEEK_API_KEY", secret)
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://user:" + secret + "@example.invalid")
    app = GuiApplicationService(_library(tmp_path), _Runtime())

    assert app.outlines.proposal_executor is None
    status = app.proposal_provider_status()
    assert status["configured"] is False
    assert status["reason_code"] == PROPOSAL_BACKEND_UNAVAILABLE
    assert status["base_url"] == DEEPSEEK_BASE_URL
    assert secret not in repr(app.proposal_provider_config)
    assert secret not in repr(status)


def test_config_timeout_validation_is_fail_closed():
    config = ProposalProviderConfig.from_env(
        {
            "DEEPSEEK_API_KEY": "secret",
            "DEEPSEEK_TIMEOUT_SECONDS": "not-a-number",
        }
    )
    assert config.ready is False
    assert config.readiness()["timeout_seconds"] is None
    assert config.readiness()["reason_code"] == PROPOSAL_BACKEND_UNAVAILABLE


def test_config_endpoint_policy_requires_https_loopback_or_allowlist() -> None:
    canonical = ProposalProviderConfig.from_env({"DEEPSEEK_API_KEY": "secret"})
    assert canonical.ready is True

    loopback = ProposalProviderConfig.from_env(
        {"DEEPSEEK_API_KEY": "secret", "DEEPSEEK_BASE_URL": "http://127.0.0.1:8000"}
    )
    assert loopback.ready is True

    gateway = ProposalProviderConfig.from_env(
        {"DEEPSEEK_API_KEY": "secret", "DEEPSEEK_BASE_URL": "https://gateway.example/v1"}
    )
    assert gateway.ready is True

    refused = ProposalProviderConfig.from_env(
        {"DEEPSEEK_API_KEY": "secret", "DEEPSEEK_BASE_URL": "http://example.test"}
    )
    assert refused.ready is False
    assert refused.readiness()["reason_code"] == PROPOSAL_BACKEND_UNAVAILABLE
    assert refused.readiness()["base_url"] == DEEPSEEK_BASE_URL