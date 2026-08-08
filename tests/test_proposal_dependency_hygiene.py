"""Dependency hygiene gates for the Proposal/Knowledge boundary.

These tests exist so the ``knowledge -> proposal_execution`` edge and the
triplicated knowledge-kind catalog cannot silently return after a refactor.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

from novel_rag.knowledge.contracts import KNOWLEDGE_KIND_TO_DOCUMENT_TYPE
from novel_rag.knowledge_middleware.contracts import KNOWLEDGE_KIND_LABELS
from novel_rag.proposal_execution.semantic import KNOWLEDGE_KINDS

ROOT = Path(__file__).resolve().parents[1]
KNOWLEDGE_ROOT = ROOT / "novel_rag" / "knowledge"


def _import_probe(script: str) -> None:
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_knowledge_then_proposal_execution_import_order() -> None:
    _import_probe("import novel_rag.knowledge; import novel_rag.proposal_execution")


def test_proposal_execution_then_knowledge_import_order() -> None:
    _import_probe("import novel_rag.proposal_execution; import novel_rag.knowledge")


def test_knowledge_package_never_imports_proposal_execution() -> None:
    pattern = re.compile(r"^\s*(from|import)\s+.*proposal_execution", re.MULTILINE)
    offenders = [
        str(path.relative_to(ROOT))
        for path in KNOWLEDGE_ROOT.rglob("*.py")
        if pattern.search(path.read_text(encoding="utf-8"))
    ]
    assert not offenders, f"knowledge/ must not import proposal_execution: {offenders}"


def test_knowledge_service_has_no_lazy_attribute_seam() -> None:
    init_source = (ROOT / "novel_rag" / "knowledge" / "__init__.py").read_text(encoding="utf-8")
    assert "__getattr__" not in init_source
    from novel_rag.knowledge import KnowledgeService

    assert KnowledgeService.__name__ == "KnowledgeService"


def test_knowledge_kind_catalog_is_single_authority() -> None:
    authoritative_keys = frozenset(KNOWLEDGE_KIND_TO_DOCUMENT_TYPE)
    assert KNOWLEDGE_KINDS == authoritative_keys
    assert set(KNOWLEDGE_KIND_LABELS) == authoritative_keys


def test_knowledge_proposal_request_lives_in_knowledge_contracts() -> None:
    from novel_rag.knowledge import KnowledgeProposalRequest

    assert KnowledgeProposalRequest.__module__ == "novel_rag.knowledge.contracts"
    with pytest.raises((AttributeError, ImportError)):
        # proposal_execution must not keep re-exposing the Knowledge domain DTO.
        from novel_rag.proposal_execution import KnowledgeProposalRequest  # type: ignore[attr-defined]
