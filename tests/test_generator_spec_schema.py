from __future__ import annotations

import copy

import yaml

from novel_rag.generator import validate_generator_specs
from novel_rag.service import load_valid_documents

from .generator_support import GENERATOR_DOC_IDS, _generator_document, initialize_generator_library
from .planning_support import write_yaml


def test_generator_specs_are_valid_and_all_seven_are_active(tmp_path):
    initialize_generator_library(tmp_path)
    result = validate_generator_specs(tmp_path)["generator_spec_validation"]
    assert result["valid"] is True
    assert result["active"] == 7
    assert set(result["document_ids"]) == set(GENERATOR_DOC_IDS)


def test_generator_spec_rejects_missing_metadata(tmp_path):
    initialize_generator_library(tmp_path)
    path = tmp_path / "shared/generator/active/global/generator-global-v1.0.yaml"
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    value["metadata"].pop("generator_id")
    write_yaml(path, value)
    result = validate_generator_specs(tmp_path)["generator_spec_validation"]
    assert result["valid"] is False
    assert any("generator_id" in error for error in result["errors"])


def test_generator_spec_rejects_one_time_runtime_content(tmp_path):
    initialize_generator_library(tmp_path)
    path = tmp_path / "shared/generator/active/global/generator-global-v1.0.yaml"
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    value["generator"]["generator_input"] = {"chapter": 18}
    write_yaml(path, value)
    _, issues = load_valid_documents(tmp_path)
    assert any("runtime" in issue.message and "generator_input" in issue.message for issue in issues)


def test_generator_supersedes_requires_deprecated_same_family(tmp_path):
    initialize_generator_library(tmp_path)
    active_path = tmp_path / "shared/generator/active/global/generator-dialogue-v1.0.yaml"
    active = yaml.safe_load(active_path.read_text(encoding="utf-8"))
    old = copy.deepcopy(_generator_document("generator-dialogue"))
    old["metadata"].update({"document_id": "generator-dialogue-v0.9", "version": "0.9", "status": "deprecated"})
    active["metadata"]["supersedes"] = "generator-dialogue-v0.9"
    write_yaml(active_path, active)
    old_path = tmp_path / "shared/generator/deprecated/generator-dialogue-v0.9.yaml"
    write_yaml(old_path, old)
    _, issues = load_valid_documents(tmp_path)
    assert not issues
    old["metadata"]["status"] = "active"
    write_yaml(old_path, old)
    _, issues = load_valid_documents(tmp_path)
    assert any("deprecated/archived" in issue.message for issue in issues)
