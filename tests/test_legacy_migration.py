from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import yaml

from novel_rag.legacy_migration import ApprovedLegacyMigrationRunner
from novel_rag.writeback import WritebackPipelineError
from tests.writeback_support import STORY_ID, prepare_production_library


def _entry(source: Path, digest: str) -> dict[str, object]:
    return {
        "migration_id": f"{STORY_ID}-main-v01-c001",
        "status": "READY",
        "migration_state": "APPROVED_PENDING_WRITEBACK",
        "draft_path": source.name,
        "draft_sha256": digest,
        "approved_sha256": digest,
        "approval_evidence": {
            "kind": "test-exact-user-confirmation",
            "approved_at": "2026-07-29T00:00:00Z",
        },
        "story_id": STORY_ID,
        "timeline_id": "main",
        "volume": 1,
        "chapter": 1,
        "canonical_target": f"stories/{STORY_ID}/history/volume-01/chapter-001.yaml",
    }


def test_legacy_migration_reuses_foundation_and_reruns_idempotently(tmp_path):
    library, index, _ = prepare_production_library(tmp_path)
    source = tmp_path / "approved-chapter.txt"
    source.write_text("Approved chapter prose.\n", encoding="utf-8")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    runner = ApprovedLegacyMigrationRunner(tmp_path, library, index)
    first = runner.execute(_entry(source, digest))
    assert first["status"] == "migrated"
    assert first["verification"]["status"] == "passed"
    assert first["verification"]["runtime_artifact_indexed"] == 0
    assert first["verification"]["isolation"]["cross_story_leaks"] == 0
    target = library / f"stories/{STORY_ID}/history/volume-01/chapter-001.yaml"
    document = yaml.safe_load(target.read_text(encoding="utf-8"))
    assert document["metadata"]["source_draft_sha256"] == digest
    second = runner.execute(_entry(source, digest))
    assert second["status"] == "already_migrated"
    assert second["model_calls"] == 0
    assert second["production_mutations"] == 0
    assert second["duplicate_history"] == 0
    assert second["duplicate_state"] == 0
    assert second["duplicate_index"] == 0


def test_legacy_migration_rejects_an_approval_hash_mismatch(tmp_path):
    library, index, _ = prepare_production_library(tmp_path)
    source = tmp_path / "approved-chapter.txt"
    source.write_text("Changed chapter prose.\n", encoding="utf-8")
    runner = ApprovedLegacyMigrationRunner(tmp_path, library, index)
    with pytest.raises(WritebackPipelineError) as caught:
        runner.execute(_entry(source, "0" * 64))
    assert caught.value.code == "LEGACY_APPROVAL_HASH_MISMATCH"
