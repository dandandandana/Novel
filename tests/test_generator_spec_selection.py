from __future__ import annotations

import copy

import pytest
import yaml

from novel_rag.generator import GeneratorPipelineError, select_generator_specs

from .generator_support import (
    GENERATOR_DOC_IDS,
    _generator_document,
    initialize_generator_library,
)
from .planning_support import rebuild_fixture_indexes, write_yaml


def _add_override(root, story_id: str, document_id: str, *, scope="task", task="chapter_generation", scene="dialogue", priority="highest"):
    value = copy.deepcopy(_generator_document("generator-dialogue"))
    value["metadata"].update({
        "document_id": document_id,
        "story_id": story_id,
        "timeline_id": "main",
        "generator_scope": scope,
        "task_type": task,
        "scene_type": scene,
        "priority": priority,
        "version": document_id.rsplit("-v", 1)[-1],
    })
    path = root / "stories" / story_id / "system-overrides/generator/active" / f"{document_id}.yaml"
    write_yaml(path, value)
    module_path = root / "stories" / story_id / "registry/module-map.yaml"
    module_map = yaml.safe_load(module_path.read_text(encoding="utf-8"))
    row = next(row for row in module_map["modules"] if row["module_type"] == "generator_spec")
    row["active_versions"].append(document_id)
    write_yaml(module_path, module_map)
    return path


def test_selects_exact_seven_active_specs_from_index(tmp_path):
    index = initialize_generator_library(tmp_path)
    rebuild_fixture_indexes(tmp_path, index)
    selected = select_generator_specs(
        tmp_path, index, story_id="outline-pipeline-fixture", timeline_id="main",
        task_type="chapter_generation", scene_types=["dialogue"],
    )
    assert set(selected.document_ids) == set(GENERATOR_DOC_IDS)
    assert not selected.conflicts


def test_deprecated_module_cannot_be_selected(tmp_path):
    index = initialize_generator_library(tmp_path)
    path = tmp_path / "shared/generator/active/global/generator-dialogue-v1.0.yaml"
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    value["metadata"]["status"] = "deprecated"
    write_yaml(path, value)
    defaults_path = tmp_path / "shared/registry/module-defaults.yaml"
    defaults = yaml.safe_load(defaults_path.read_text(encoding="utf-8"))
    next(row for row in defaults["modules"] if row["module_type"] == "generator_spec")["active_versions"].remove("generator-dialogue-v1.0")
    write_yaml(defaults_path, defaults)
    module_path = tmp_path / "stories/outline-pipeline-fixture/registry/module-map.yaml"
    module_map = yaml.safe_load(module_path.read_text(encoding="utf-8"))
    next(row for row in module_map["modules"] if row["module_type"] == "generator_spec")["active_versions"].remove("generator-dialogue-v1.0")
    write_yaml(module_path, module_map)
    rebuild_fixture_indexes(tmp_path, index)
    with pytest.raises(GeneratorPipelineError) as caught:
        select_generator_specs(
            tmp_path, index, story_id="outline-pipeline-fixture", timeline_id="main",
            task_type="chapter_generation", scene_types=["dialogue"],
        )
    assert caught.value.code == "GENERATOR_SPEC_NOT_FOUND"


def test_task_scene_exact_override_wins_only_when_matching(tmp_path):
    index = initialize_generator_library(tmp_path)
    _add_override(tmp_path, "outline-pipeline-fixture", "generator-dialogue-task-v1.1")
    rebuild_fixture_indexes(tmp_path, index)
    matched = select_generator_specs(
        tmp_path, index, story_id="outline-pipeline-fixture", timeline_id="main",
        task_type="chapter_generation", scene_types=["dialogue"],
    )
    assert "generator-dialogue-task-v1.1" in matched.document_ids
    assert "generator-dialogue-v1.0" not in matched.document_ids
    unmatched = select_generator_specs(
        tmp_path, index, story_id="outline-pipeline-fixture", timeline_id="main",
        task_type="chapter_generation", scene_types=["action"],
    )
    assert "generator-dialogue-v1.0" in unmatched.document_ids
    assert "generator-dialogue-task-v1.1" not in unmatched.document_ids


def test_story_override_never_leaks_to_other_story(tmp_path):
    stories = ("outline-pipeline-fixture", "second-generator-story")
    index = initialize_generator_library(tmp_path, stories=stories)
    _add_override(tmp_path, stories[0], "generator-dialogue-story-a-v1.1", scope="story", task="all", scene="all")
    rebuild_fixture_indexes(tmp_path, index)
    first = select_generator_specs(
        tmp_path, index, story_id=stories[0], timeline_id="main",
        task_type="chapter_generation", scene_types=["dialogue"],
    )
    second = select_generator_specs(
        tmp_path, index, story_id=stories[1], timeline_id="main",
        task_type="chapter_generation", scene_types=["dialogue"],
    )
    assert "generator-dialogue-story-a-v1.1" in first.document_ids
    assert "generator-dialogue-story-a-v1.1" not in second.document_ids
    assert "generator-dialogue-v1.0" in second.document_ids


def test_equal_mandatory_specificity_conflict_stops(tmp_path):
    index = initialize_generator_library(tmp_path)
    _add_override(tmp_path, "outline-pipeline-fixture", "generator-dialogue-conflict-a-v1.1")
    _add_override(tmp_path, "outline-pipeline-fixture", "generator-dialogue-conflict-b-v1.1")
    rebuild_fixture_indexes(tmp_path, index)
    with pytest.raises(GeneratorPipelineError) as caught:
        select_generator_specs(
            tmp_path, index, story_id="outline-pipeline-fixture", timeline_id="main",
            task_type="chapter_generation", scene_types=["dialogue"],
        )
    assert caught.value.code == "GENERATOR_SPEC_CONFLICT"
