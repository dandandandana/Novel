from scripts.check_proposal_smoke_evidence import check_proposal_evidence


def _proposal(domain: str) -> dict:
    outline = domain == "outline"
    document = {
        "proposal_document_id": ("outline-" if outline else "knowledge-") + "server-id",
        "included": True,
        "version_intention": "auto_increment" if outline else None,
    }
    if outline:
        document["operation_intention"] = "add"
    return {
        "schema_version": f"{domain}-import-v0.1",
        "source_upload_id": "up-synthetic",
        "source_upload_sha256": "a" * 64,
        **({"provenance": {
            "producer": "knowledge_proposal_executor",
            "semantic_schema_version": "knowledge-semantic-v0.1",
        }} if not outline else {}),
        "documents": [document],
    }


def test_domain_evidence_defaults_are_checked_separately() -> None:
    assert check_proposal_evidence("outline", _proposal("outline")) == []
    assert check_proposal_evidence("knowledge", _proposal("knowledge")) == []


def test_knowledge_does_not_require_or_accept_outline_only_defaults() -> None:
    proposal = _proposal("knowledge")
    proposal["documents"][0]["operation_intention"] = "add"
    proposal["documents"][0]["version_intention"] = "auto_increment"

    failures = check_proposal_evidence("knowledge", proposal)

    assert "documents[0] contains Outline-only operation field" in failures
    assert "documents[0] Knowledge version intention mismatch" in failures
