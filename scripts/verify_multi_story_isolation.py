from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from novel_rag.index import SqliteIndex, rebuild_isolated_indexes, search_isolated
from novel_rag.layout import shared_index_path, story_index_path
from novel_rag.outline import get_outline_stack
from novel_rag.planning import build_planning_request, run_planning_pipeline
from novel_rag.generator import select_generator_specs
from novel_rag.audit import select_audit_specs
from novel_rag.scaffold import create_story
from novel_rag.service import load_valid_documents
from tests.planning_support import (
    DeterministicPlanningExecutor,
    import_planning_outlines,
    initialize_planning_library,
)
from tests.generator_support import _generator_document, initialize_generator_library
from tests.audit_support import audit_document, initialize_audit_library


def write_yaml(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(value, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def story_document(story_id: str, marker: str) -> dict:
    return {
        "metadata": {
            "document_id": f"{story_id}-sentinel-v1.0",
            "story_id": story_id,
            "timeline_id": "main",
            "document_type": "canon",
            "title": f"{story_id} 独立人物",
            "status": "canon",
            "version": "1.0",
        },
        "content": f"isolation_probe {marker}",
    }


def outline_document(story_id: str, marker: str) -> dict:
    key = f"{story_id}|main|series||||main"
    return {
        "metadata": {
            "document_id": f"{story_id}-outline-v1.0",
            "document_key": key,
            "story_id": story_id,
            "timeline_id": "main",
            "document_type": "outline",
            "outline_level": "series",
            "outline_id": "main",
            "title": "相同标题",
            "status": "active",
            "version": "1.0",
            "source_hash": f"hash-{story_id}",
        },
        "outline": {
            "summary": f"hierarchical_outline_probe {marker}",
            "opening_state": "",
            "goals": [], "must_happen": [], "must_preserve": [], "should_happen": [],
            "may_happen": [], "must_not_happen": [], "required_events": [], "required_order": [],
            "required_dialogue": [], "required_images": [], "required_reveals": [],
            "forbidden_reveals": [], "character_changes": [], "relationship_changes": [],
            "required_result": "", "ending_state": "", "future_hooks": [], "nodes": [], "overrides": [],
        },
    }


def main() -> None:
    temp_parent = ROOT / ".test-tmp"
    temp_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="novel-rag-isolation-", dir=temp_parent) as temp_name:
        library = Path(temp_name) / "novel-rag"
        write_yaml(library / "registry" / "layout.yaml", {"layout_version": "2.0"})
        write_yaml(library / "registry" / "stories.yaml", {"stories": []})
        write_yaml(
            library / "shared" / "registry" / "module-defaults.yaml",
            {"modules": [{"module_type": "rule", "active_versions": ["shared-sentinel-v1.0"]}]},
        )
        write_yaml(
            library / "shared" / "registry" / "version-map.yaml",
            {"versions": [{"document_family": "shared-sentinel", "current": "shared-sentinel-v1.0"}]},
        )
        write_yaml(
            library / "shared" / "rules" / "active" / "sentinel.yaml",
            {
                "metadata": {
                    "document_id": "shared-sentinel-v1.0",
                    "story_id": "__shared__",
                    "timeline_id": "global",
                    "document_type": "rule",
                    "module_type": "ruler",
                    "priority": "global",
                    "enforcement": "mandatory",
                    "title": "共享系统哨兵",
                    "status": "active",
                    "version": "1.0",
                },
                "rule": {"content": "isolation_probe shared_system"},
            },
        )

        for story_id, title, marker in (
            ("blue-novel", "蓝色小说", "blue_character"),
            ("red-novel", "红色小说", "red_character"),
        ):
            story = create_story(library, story_id=story_id, title=title)
            write_yaml(story / "canon" / "sentinel.yaml", story_document(story_id, marker))
            write_yaml(story / "outline" / "series" / "main.yaml", outline_document(story_id, marker))
            version_map = yaml.safe_load((story / "registry" / "version-map.yaml").read_text(encoding="utf-8"))
            version_map["versions"].append({
                "document_family": f"outline:{story_id}|main|series||||main",
                "current": f"{story_id}-outline-v1.0",
                "supersedes": [],
            })
            write_yaml(story / "registry" / "version-map.yaml", version_map)

        documents, issues = load_valid_documents(library)
        if issues:
            raise AssertionError("\n".join(f"{issue.path}: {issue.message}" for issue in issues))
        index_root = library / "index"
        rebuild_isolated_indexes(index_root, documents, ["blue-novel", "red-novel"])

        blue = search_isolated(index_root, "isolation_probe", "blue-novel", "main", limit=10)
        red = search_isolated(index_root, "isolation_probe", "red-novel", "main", limit=10)
        blue_ids = {item.document_id for item in blue}
        red_ids = {item.document_id for item in red}
        if blue_ids != {"blue-novel-sentinel-v1.0", "shared-sentinel-v1.0"}:
            raise AssertionError(f"blue isolation failed: {sorted(blue_ids)}")
        if red_ids != {"red-novel-sentinel-v1.0", "shared-sentinel-v1.0"}:
            raise AssertionError(f"red isolation failed: {sorted(red_ids)}")
        blue_without_shared = search_isolated(
            index_root,
            "isolation_probe",
            "blue-novel",
            "main",
            limit=10,
            include_shared=False,
        )
        if {item.document_id for item in blue_without_shared} != {"blue-novel-sentinel-v1.0"}:
            raise AssertionError("--no-shared boundary failed")

        blue_stack = get_outline_stack(library, index_root, story_id="blue-novel", timeline_id="main")
        red_stack = get_outline_stack(library, index_root, story_id="red-novel", timeline_id="main")
        if [source["document_id"] for source in blue_stack.sources] != ["blue-novel-outline-v1.0"]:
            raise AssertionError("blue outline stack leaked")
        if [source["document_id"] for source in red_stack.sources] != ["red-novel-outline-v1.0"]:
            raise AssertionError("red outline stack leaked")
        shared_outlines = SqliteIndex(shared_index_path(index_root)).filter_documents(
            "__shared__", "global", document_type="outline", statuses=["active"]
        )
        if shared_outlines:
            raise AssertionError("shared.db contains story Outline")
        red_db = story_index_path(index_root, "red-novel")
        red_hash_before = red_db.read_bytes()
        blue_documents = [d for d in documents if d.metadata.get("story_id") == "blue-novel"]
        SqliteIndex(story_index_path(index_root, "blue-novel")).rebuild(blue_documents)
        if red_db.read_bytes() != red_hash_before:
            raise AssertionError("rebuilding blue index changed red index")

        planning_library = Path(temp_name) / "planning-library"
        planning_stories = ("planning-blue", "planning-red")
        planning_index = initialize_planning_library(planning_library, stories=planning_stories)
        for planning_story in planning_stories:
            import_planning_outlines(planning_library, planning_index, story_id=planning_story)
        planning_results = {}
        for planning_story in planning_stories:
            planning_request = build_planning_request(
                story_id=planning_story,
                timeline_id="main",
                volume=4,
                chapter=18,
            )
            planning_results[planning_story] = run_planning_pipeline(
                planning_library,
                planning_index,
                planning_request,
                executor=DeterministicPlanningExecutor(),
            )["planning_result"]
        blue_planning = yaml.safe_dump(planning_results["planning-blue"], allow_unicode=True)
        red_planning = yaml.safe_dump(planning_results["planning-red"], allow_unicode=True)
        if "planning-red" in blue_planning or "planning-blue" in red_planning:
            raise AssertionError("planning cross-story input leaked")
        for planning_story, result in planning_results.items():
            if result["task_identity"]["story_id"] != planning_story:
                raise AssertionError("planning task identity crossed story boundary")
            if any(
                row.get("story_id") != planning_story
                for row in result["retrieved_context"]["source_index"]
            ):
                raise AssertionError("planning retrieved_context crossed story boundary")

        generator_library = Path(temp_name) / "generator-library"
        generator_stories = ("generator-blue", "generator-red")
        generator_index = initialize_generator_library(generator_library, stories=generator_stories)
        override = _generator_document("generator-dialogue")
        override["metadata"].update({
            "document_id": "generator-dialogue-blue-v1.1",
            "story_id": "generator-blue",
            "timeline_id": "main",
            "generator_scope": "story",
            "task_type": "all",
            "scene_type": "all",
            "version": "1.1",
        })
        write_yaml(
            generator_library / "stories/generator-blue/system-overrides/generator/active/generator-dialogue-blue-v1.1.yaml",
            override,
        )
        blue_map_path = generator_library / "stories/generator-blue/registry/module-map.yaml"
        blue_map = yaml.safe_load(blue_map_path.read_text(encoding="utf-8"))
        next(row for row in blue_map["modules"] if row["module_type"] == "generator_spec")["active_versions"].append(
            "generator-dialogue-blue-v1.1"
        )
        write_yaml(blue_map_path, blue_map)
        generator_documents, generator_issues = load_valid_documents(generator_library)
        if generator_issues:
            raise AssertionError("\n".join(f"{issue.path}: {issue.message}" for issue in generator_issues))
        rebuild_isolated_indexes(generator_index, generator_documents, list(generator_stories))
        blue_generator = select_generator_specs(
            generator_library,
            generator_index,
            story_id="generator-blue",
            timeline_id="main",
            task_type="chapter_generation",
            scene_types=["dialogue"],
        )
        red_generator = select_generator_specs(
            generator_library,
            generator_index,
            story_id="generator-red",
            timeline_id="main",
            task_type="chapter_generation",
            scene_types=["dialogue"],
        )
        if "generator-dialogue-blue-v1.1" not in blue_generator.document_ids:
            raise AssertionError("generator story override was not selected for its owner")
        if "generator-dialogue-blue-v1.1" in red_generator.document_ids:
            raise AssertionError("generator story override crossed the story boundary")
        if "generator-dialogue-v1.0" not in red_generator.document_ids:
            raise AssertionError("generator shared fallback missing for other story")

        audit_library = Path(temp_name) / "audit-library"
        audit_stories = ("audit-blue", "audit-red")
        audit_index = initialize_audit_library(audit_library, stories=audit_stories)
        audit_override = audit_document(
            "audit-character",
            document_id="audit-character-blue-v1.1",
            story_id="audit-blue",
            timeline_id="main",
            scope="story",
        )
        write_yaml(
            audit_library / "stories/audit-blue/system-overrides/audit/active/audit-character-blue-v1.1.yaml",
            audit_override,
        )
        audit_map_path = audit_library / "stories/audit-blue/registry/module-map.yaml"
        audit_map = yaml.safe_load(audit_map_path.read_text(encoding="utf-8"))
        next(row for row in audit_map["modules"] if row["module_type"] == "audit_spec")["active_versions"].append(
            "audit-character-blue-v1.1"
        )
        write_yaml(audit_map_path, audit_map)
        audit_documents, audit_issues = load_valid_documents(audit_library)
        if audit_issues:
            raise AssertionError("\n".join(f"{issue.path}: {issue.message}" for issue in audit_issues))
        rebuild_isolated_indexes(audit_index, audit_documents, list(audit_stories))
        blue_audit = select_audit_specs(
            audit_library, audit_index, story_id="audit-blue", timeline_id="main", task_type="chapter_generation"
        )
        red_audit = select_audit_specs(
            audit_library, audit_index, story_id="audit-red", timeline_id="main", task_type="chapter_generation"
        )
        if "audit-character-blue-v1.1" not in blue_audit.document_ids:
            raise AssertionError("audit story override was not selected for its owner")
        if "audit-character-blue-v1.1" in red_audit.document_ids:
            raise AssertionError("audit story override crossed the story boundary")
        if "audit-character-v1.0" not in red_audit.document_ids:
            raise AssertionError("audit shared fallback missing for other story")

        print(
            "multi_story_isolation=PASS "
            "blue=blue-novel-sentinel-v1.0+shared-sentinel-v1.0 "
            "red=red-novel-sentinel-v1.0+shared-sentinel-v1.0 "
            "outline_isolation=PASS planning_isolation=PASS generator_isolation=PASS "
            "audit_isolation=PASS cross_story_leaks=0"
        )


if __name__ == "__main__":
    main()
