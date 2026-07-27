from __future__ import annotations

import yaml
import pytest

from novel_rag.audit import AUDIT_DIMENSIONS, AuditPipelineError, select_audit_specs

from .audit_support import AUDIT_DOC_IDS, audit_document, initialize_audit_library
from .planning_support import rebuild_fixture_indexes, write_yaml


def test_selects_master_and_eight_dimensions_in_fixed_order(tmp_path):
    index_root = initialize_audit_library(tmp_path)
    rebuild_fixture_indexes(tmp_path, index_root)
    result = select_audit_specs(tmp_path, index_root, story_id="outline-pipeline-fixture", timeline_id="main", task_type="chapter_generation", scene_types=["dialogue"])
    assert len(result.documents) == 9
    assert [document.metadata["dimension"] for document in result.documents] == ["master", *AUDIT_DIMENSIONS]


def test_deprecated_audit_is_excluded(tmp_path):
    index_root = initialize_audit_library(tmp_path)
    deprecated = audit_document("audit-style", document_id="audit-style-v0.9", status="deprecated")
    deprecated["metadata"]["version"] = "0.9"
    write_yaml(tmp_path / "shared/audit/deprecated/audit-style-v0.9.yaml", deprecated)
    rebuild_fixture_indexes(tmp_path, index_root)
    result = select_audit_specs(tmp_path, index_root, story_id="outline-pipeline-fixture", timeline_id="main", task_type="chapter_generation")
    assert "audit-style-v0.9" not in result.document_ids
    assert any(row["document_id"] == "audit-style-v0.9" for row in result.excluded)


def test_mandatory_same_scope_conflict_stops(tmp_path):
    story = "outline-pipeline-fixture"
    index_root = initialize_audit_library(tmp_path)
    ids = []
    for suffix in ("a", "b"):
        document_id = f"audit-continuity-{suffix}-v1.0"
        ids.append(document_id)
        value = audit_document("audit-continuity", document_id=document_id, story_id=story, timeline_id="main", scope="story")
        write_yaml(tmp_path / "stories" / story / "system-overrides/audit/active" / f"{document_id}.yaml", value)
    path = tmp_path / "stories" / story / "registry/module-map.yaml"
    module_map = yaml.safe_load(path.read_text(encoding="utf-8"))
    audit_row = next(row for row in module_map["modules"] if row["module_type"] == "audit_spec")
    audit_row["active_versions"].extend(ids)
    write_yaml(path, module_map)
    rebuild_fixture_indexes(tmp_path, index_root)
    with pytest.raises(AuditPipelineError, match="mandatory 冲突") as caught:
        select_audit_specs(tmp_path, index_root, story_id=story, timeline_id="main", task_type="chapter_generation")
    assert caught.value.code == "AUDIT_SPEC_CONFLICT"


def test_story_override_does_not_leak_to_another_story(tmp_path):
    stories = ("outline-pipeline-fixture", "second-fixture")
    index_root = initialize_audit_library(tmp_path, stories=stories)
    override_id = "audit-character-story-v1.0"
    value = audit_document("audit-character", document_id=override_id, story_id=stories[0], timeline_id="main", scope="story")
    write_yaml(tmp_path / "stories" / stories[0] / "system-overrides/audit/active" / f"{override_id}.yaml", value)
    path = tmp_path / "stories" / stories[0] / "registry/module-map.yaml"
    module_map = yaml.safe_load(path.read_text(encoding="utf-8"))
    next(row for row in module_map["modules"] if row["module_type"] == "audit_spec")["active_versions"].append(override_id)
    write_yaml(path, module_map)
    rebuild_fixture_indexes(tmp_path, index_root)
    first = select_audit_specs(tmp_path, index_root, story_id=stories[0], timeline_id="main", task_type="chapter_generation")
    second = select_audit_specs(tmp_path, index_root, story_id=stories[1], timeline_id="main", task_type="chapter_generation")
    assert override_id in first.document_ids
    assert override_id not in second.document_ids
