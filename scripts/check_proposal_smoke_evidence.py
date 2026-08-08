"""Domain-aware checks for persisted Proposal smoke evidence."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal


Domain = Literal["outline", "knowledge"]


def check_proposal_evidence(domain: Domain, proposal: Mapping[str, Any]) -> list[str]:
    """Return evidence mismatches without replacing domain Schema validation."""

    expected_prefix = "outline-" if domain == "outline" else "knowledge-"
    failures: list[str] = []
    if proposal.get("schema_version") != f"{domain}-import-v0.1":
        failures.append("proposal schema version mismatch")
    if not proposal.get("source_upload_id") or not proposal.get("source_upload_sha256"):
        failures.append("immutable source identity missing")
    if domain == "knowledge":
        provenance = proposal.get("provenance")
        if not isinstance(provenance, Mapping):
            failures.append("Knowledge proposal provenance missing")
        else:
            if provenance.get("producer") != "knowledge_proposal_executor":
                failures.append("Knowledge proposal producer mismatch")
            if provenance.get("semantic_schema_version") != "knowledge-semantic-v0.1":
                failures.append("Knowledge semantic schema version mismatch")

    documents = proposal.get("documents")
    if not isinstance(documents, list) or not documents:
        return [*failures, "proposal documents missing"]
    for index, document in enumerate(documents):
        if not isinstance(document, Mapping):
            failures.append(f"documents[{index}] is not an object")
            continue
        if not str(document.get("proposal_document_id", "")).startswith(expected_prefix):
            failures.append(f"documents[{index}] server identity mismatch")
        if document.get("included") is not True:
            failures.append(f"documents[{index}] included default mismatch")
        if domain == "outline":
            if document.get("operation_intention") != "add":
                failures.append(f"documents[{index}] Outline operation default mismatch")
            if document.get("version_intention") != "auto_increment":
                failures.append(f"documents[{index}] Outline version default mismatch")
        else:
            if "operation_intention" in document:
                failures.append(f"documents[{index}] contains Outline-only operation field")
            if document.get("version_intention") is not None:
                failures.append(f"documents[{index}] Knowledge version intention mismatch")
    return failures


__all__ = ["check_proposal_evidence"]
