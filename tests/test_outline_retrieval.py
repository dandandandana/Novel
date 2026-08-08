from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import yaml

from novel_rag.outline import import_outline_documents, normalize_sources as _normalize_sources
from novel_rag.scaffold import create_story


FIXTURES = Path(__file__).parent / "fixtures" / "outline"


def normalize_sources(sources, **kwargs):
    values = [Path(source) for source in sources]
    workspace_root = kwargs.pop("workspace_root", None)
    if workspace_root is None:
        repo_root = Path(__file__).resolve().parents[1]
        try:
            for source in values:
                source.resolve().relative_to(repo_root)
        except ValueError:
            workspace_root = values[0].resolve().parent
        else:
            workspace_root = repo_root
    return _normalize_sources(values, workspace_root=workspace_root, **kwargs)


def write_yaml(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(value, allow_unicode=True, sort_keys=False), encoding="utf-8")


def initialize_library(root: Path) -> None:
    write_yaml(root / "registry/layout.yaml", {"layout_version": "2.0"})
    write_yaml(root / "registry/stories.yaml", {"stories": []})
    write_yaml(root / "shared/registry/module-defaults.yaml", {"modules": []})
    write_yaml(root / "shared/registry/version-map.yaml", {"versions": []})
    create_story(root, story_id="fixture-story", title="fixture")
    create_story(root, story_id="other-story", title="other")
    timelines_path = root / "stories/fixture-story/registry/timelines.yaml"
    timelines = yaml.safe_load(timelines_path.read_text(encoding="utf-8"))
    timelines["timelines"].append({
        "story_id": "fixture-story", "timeline_id": "alternate", "name": "IF", "status": "alternate"
    })
    write_yaml(timelines_path, timelines)


def metadata(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))["metadata"]


def test_existing_retrieval_runner_supports_exact_outline_and_stack_cases(tmp_path):
    initialize_library(tmp_path)
    index_root = tmp_path / "index"
    main_docs = normalize_sources(
        [FIXTURES / "multi-level.md"], story_id="fixture-story", timeline_id="main"
    )
    import_outline_documents(tmp_path, index_root, main_docs)

    chapter_19_source = tmp_path / "chapter-19.txt"
    chapter_19_source.write_text("另一章：\n1. other_chapter_marker。", encoding="utf-8")
    chapter_19 = normalize_sources(
        [chapter_19_source], story_id="fixture-story", timeline_id="main",
        level="chapter", volume=4, chapter=19,
    )
    import_outline_documents(tmp_path, index_root, chapter_19)

    alternate_docs = normalize_sources(
        [FIXTURES / "multi-level.md"], story_id="fixture-story", timeline_id="alternate"
    )
    import_outline_documents(tmp_path, index_root, alternate_docs)
    other_docs = normalize_sources(
        [FIXTURES / "multi-level.md"], story_id="other-story", timeline_id="main"
    )
    import_outline_documents(tmp_path, index_root, other_docs)

    replacement_source = tmp_path / "chapter-replacement.txt"
    replacement_source.write_text("战后修正期：\n1. outline_semantic_marker 立香重新报告情况。", encoding="utf-8")
    replacement = normalize_sources(
        [replacement_source], story_id="fixture-story", timeline_id="main",
        level="chapter", volume=4, chapter=18,
    )
    import_outline_documents(tmp_path, index_root, replacement, replace=True)

    root = tmp_path / "stories/fixture-story/outline"
    series = metadata(root / "series/main.yaml")
    volume = metadata(root / "volumes/volume-04.yaml")
    chapter = metadata(root / "chapters/volume-04/chapter-018.yaml")
    old_chapter = metadata(root / "chapters/volume-04/deprecated/chapter-018-v1.0.yaml")
    scene = metadata(root / "scenes/volume-04/chapter-018/scene-002.yaml")
    other_chapter = metadata(root / "chapters/volume-04/chapter-019.yaml")

    common = {
        "story_id": "fixture-story", "timeline_id": "main",
        "document_types": ["outline"], "include_shared": False,
    }
    cases = [
        {"id": "outline-series-exact", **common, "query": "unused", "exact_metadata": {"outline_level": "series"}, "expected_document_ids": [series["document_id"]]},
        {"id": "outline-volume-exact", **common, "query": "unused", "exact_metadata": {"outline_level": "volume", "volume": 4}, "expected_document_ids": [volume["document_id"]]},
        {"id": "outline-chapter-exact", **common, "query": "unused", "exact_metadata": {"outline_level": "chapter", "volume": 4, "chapter": 18}, "expected_document_ids": [chapter["document_id"]], "forbidden_document_ids": [other_chapter["document_id"]]},
        {"id": "outline-scene-exact", **common, "query": "unused", "exact_metadata": {"outline_level": "scene", "volume": 4, "chapter": 18, "scene": 2}, "expected_document_ids": [scene["document_id"]]},
        {"id": "outline-no-other-timeline", **common, "query": "unused", "exact_metadata": {"outline_level": "series"}, "expected_document_ids": [series["document_id"]], "forbidden_document_ids": [alternate_docs[0]["metadata"]["document_id"]]},
        {"id": "outline-no-other-story", **common, "query": "unused", "exact_metadata": {"outline_level": "series"}, "expected_document_ids": [series["document_id"]], "forbidden_document_ids": [other_docs[0]["metadata"]["document_id"]]},
        {"id": "outline-deprecated-excluded", **common, "query": "unused", "exact_metadata": {"outline_level": "chapter", "volume": 4, "chapter": 18}, "expected_document_ids": [chapter["document_id"]], "forbidden_document_ids": [old_chapter["document_id"]], "forbidden_statuses": ["deprecated"]},
        {"id": "outline-natural-content", **common, "query": "outline_semantic_marker", "expected_document_ids": [chapter["document_id"]], "forbidden_statuses": ["deprecated"]},
        {"id": "outline-stack-order", **common, "query": "unused", "outline_stack": {"volume": 4, "chapter": 18, "scene": 2}, "expected_document_ids": [series["document_id"], volume["document_id"], chapter["document_id"], scene["document_id"]], "expected_document_order": [series["document_id"], volume["document_id"], chapter["document_id"], scene["document_id"]]},
        {"id": "outline-chapter-19-exact", **common, "query": "unused", "exact_metadata": {"outline_level": "chapter", "volume": 4, "chapter": 19}, "expected_document_ids": [other_chapter["document_id"]], "forbidden_document_ids": [chapter["document_id"]]},
    ]
    write_yaml(tmp_path / "stories/fixture-story/retrieval-tests.yaml", {"tests": cases})
    write_yaml(tmp_path / "stories/other-story/retrieval-tests.yaml", {"tests": []})
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path(__file__).parents[1])
    completed = subprocess.run(
        [sys.executable, str(Path(__file__).parents[1] / "scripts/run_retrieval_tests.py"),
         "--library", str(tmp_path), "--index", str(index_root)],
        cwd=Path(__file__).parents[1], env=env, capture_output=True, text=True, check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "retrieval_cases=10 failures=0" in completed.stdout
