from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from novel_rag.documents import RagDocument
from novel_rag.index import SqliteIndex
from novel_rag.outline import (
    OutlineConflictError,
    OutlineError,
    OutlineStack,
    get_outline_stack,
    import_outline_documents,
    normalize_sources as _normalize_sources,
    resolve_outline_contract,
)
from novel_rag.scaffold import create_story


def write_yaml(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(value, allow_unicode=True, sort_keys=False), encoding="utf-8")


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


def initialize_library(root: Path) -> None:
    write_yaml(root / "registry/layout.yaml", {"layout_version": "2.0"})
    write_yaml(root / "registry/stories.yaml", {"stories": []})
    write_yaml(root / "shared/registry/module-defaults.yaml", {"modules": []})
    write_yaml(root / "shared/registry/version-map.yaml", {"versions": []})
    create_story(root, story_id="fixture-story", title="fixture")


def source_document(
    path: Path,
    level: str,
    outline: dict,
    *,
    timeline="main",
    volume=None,
    chapter=None,
    scene=None,
    title=None,
) -> Path:
    value = {
        "metadata": {
            "story_id": "fixture-story", "timeline_id": timeline,
            "document_type": "outline", "outline_level": level,
            "outline_id": "main" if level == "series" else None,
            "title": title or level, "volume": volume, "chapter": chapter, "scene": scene,
        },
        "outline": outline,
    }
    write_yaml(path, value)
    return path


def import_source(root: Path, path: Path):
    documents = normalize_sources([path])
    import_outline_documents(root, root / "index", documents)
    return documents


def direct_stack(documents: list[dict], *paths: Path) -> OutlineStack:
    rag_documents = tuple(
        RagDocument(path, value["metadata"], {"outline": value["outline"]})
        for value, path in zip(documents, paths)
    )
    sources = tuple({
        "outline_level": value["metadata"]["outline_level"],
        "document_key": value["metadata"]["document_key"],
        "document_id": value["metadata"]["document_id"],
        "path": str(path), "version": value["metadata"]["version"],
    } for value, path in zip(documents, paths))
    return OutlineStack(
        {"story_id": "fixture-story", "timeline_id": "main", "volume": 4, "chapter": 18, "scene": None},
        sources, rag_documents, (),
    )


def test_partial_stack_is_stable_and_reports_missing_levels(tmp_path):
    initialize_library(tmp_path)
    source_document(tmp_path / "series.yaml", "series", {"summary": "全书"})
    import_source(tmp_path, tmp_path / "series.yaml")
    stack = get_outline_stack(
        tmp_path, tmp_path / "index", story_id="fixture-story", timeline_id="main",
        volume=4, chapter=18, scene=2,
    )
    assert [source["outline_level"] for source in stack.sources] == ["series"]
    assert stack.missing_levels == ("volume", "chapter", "scene")


def test_stack_rejects_multiple_active_documents_at_same_level_coordinate(tmp_path):
    initialize_library(tmp_path)
    left_source = source_document(tmp_path / "left.yaml", "series", {"summary": "left"})
    right_source = source_document(tmp_path / "right.yaml", "series", {"summary": "right"})
    [left] = normalize_sources([left_source])
    [right] = normalize_sources([right_source])
    right["metadata"]["document_id"] = "duplicate-series-right-v1.0"
    documents = [
        RagDocument(left_source, left["metadata"], {"outline": left["outline"]}),
        RagDocument(right_source, right["metadata"], {"outline": right["outline"]}),
    ]
    index_path = tmp_path / "index/stories/fixture-story.db"
    SqliteIndex(index_path).rebuild(documents)
    with pytest.raises(OutlineConflictError, match="多个 active"):
        get_outline_stack(tmp_path, tmp_path / "index", story_id="fixture-story", timeline_id="main")


def test_inheritance_preserves_forbidden_and_must_not_with_source_trace(tmp_path):
    initialize_library(tmp_path)
    source_document(tmp_path / "series.yaml", "series", {
        "goals": ["主角最终成长"],
        "forbidden_reveals": ["幕后真名"],
        "must_not_happen": ["主角死亡"],
    })
    source_document(tmp_path / "chapter.yaml", "chapter", {
        "should_happen": ["主角第一次独立下令"],
    }, volume=4, chapter=18)
    documents = normalize_sources([tmp_path / "series.yaml", tmp_path / "chapter.yaml"])
    import_outline_documents(tmp_path, tmp_path / "index", documents)
    stack = get_outline_stack(
        tmp_path, tmp_path / "index", story_id="fixture-story", timeline_id="main", volume=4, chapter=18,
    )
    resolved = resolve_outline_contract(stack)["resolved_outline_contract"]
    assert [item["content"] for item in resolved["forbidden_reveals"]] == ["幕后真名"]
    assert [item["content"] for item in resolved["must_not_happen"]] == ["主角死亡"]
    assert resolved["forbidden_reveals"][0]["source_trace"][0]["outline_level"] == "series"
    assert resolved["should_happen"][0]["scope"] == "chapter"
    assert "generation_plan" not in resolved


def test_normal_override_replaces_ordinary_constraint_and_logs_trace(tmp_path):
    initialize_library(tmp_path)
    [series] = normalize_sources([source_document(
        tmp_path / "series.yaml", "series", {"should_happen": ["旧的普通目标"]}
    )])
    target = series["outline"]["should_happen"][0]
    series_key = series["metadata"]["document_key"]
    source_document(tmp_path / "chapter.yaml", "chapter", {
        "overrides": [{
            "override_id": "replace-old-goal",
            "target": {"document_key": series_key, "constraint_id": target["constraint_id"]},
            "operation": "replace", "replacement": {"content": "细化后的当前目标"},
            "reason": "章节范围需要具体化", "override_strength": "normal",
        }],
    }, volume=4, chapter=18)
    chapter = normalize_sources([tmp_path / "chapter.yaml"])[0]
    import_outline_documents(tmp_path, tmp_path / "index", [series, chapter])
    stack = get_outline_stack(
        tmp_path, tmp_path / "index", story_id="fixture-story", timeline_id="main", volume=4, chapter=18,
    )
    resolved = resolve_outline_contract(stack)["resolved_outline_contract"]
    assert [item["content"] for item in resolved["should_happen"]] == ["细化后的当前目标"]
    assert resolved["override_log"][0]["override_id"] == "replace-old-goal"
    assert any(trace["relation"] == "overridden" for trace in resolved["should_happen"][0]["source_trace"])


def test_hard_constraint_requires_hard_override(tmp_path):
    initialize_library(tmp_path)
    [series] = normalize_sources([source_document(
        tmp_path / "series.yaml", "series", {"forbidden_reveals": ["最终答案"]}
    )])
    target = series["outline"]["forbidden_reveals"][0]
    source_document(tmp_path / "chapter.yaml", "chapter", {
        "overrides": [{
            "target": {
                "document_key": series["metadata"]["document_key"],
                "constraint_id": target["constraint_id"],
            },
            "operation": "remove", "reason": "测试普通覆盖", "override_strength": "normal",
        }],
    }, volume=4, chapter=18)
    chapter = normalize_sources([tmp_path / "chapter.yaml"])[0]
    with pytest.raises(OutlineError, match="hard override"):
        import_outline_documents(tmp_path, tmp_path / "index", [series, chapter])
    stack = direct_stack([series, chapter], tmp_path / "series.yaml", tmp_path / "chapter.yaml")
    with pytest.raises(OutlineConflictError) as error:
        resolve_outline_contract(stack)
    assert any(item["type"] == "hard_override_required" for item in error.value.conflicts)


def test_valid_hard_override_can_remove_forbidden_constraint(tmp_path):
    initialize_library(tmp_path)
    [series] = normalize_sources([source_document(
        tmp_path / "series.yaml", "series", {"forbidden_reveals": ["最终答案"]}
    )])
    target = series["outline"]["forbidden_reveals"][0]
    source_document(tmp_path / "chapter.yaml", "chapter", {
        "overrides": [{
            "target": {
                "document_key": series["metadata"]["document_key"],
                "constraint_id": target["constraint_id"],
            },
            "operation": "remove", "reason": "作者明确允许揭示", "override_strength": "hard",
        }],
    }, volume=4, chapter=18)
    chapter = normalize_sources([tmp_path / "chapter.yaml"])[0]
    import_outline_documents(tmp_path, tmp_path / "index", [series, chapter])
    stack = get_outline_stack(
        tmp_path, tmp_path / "index", story_id="fixture-story", timeline_id="main", volume=4, chapter=18,
    )
    resolved = resolve_outline_contract(stack)["resolved_outline_contract"]
    assert resolved["forbidden_reveals"] == []
    assert resolved["override_log"][0]["override_strength"] == "hard"


def test_missing_override_target_is_hard_conflict(tmp_path):
    initialize_library(tmp_path)
    source_document(tmp_path / "chapter.yaml", "chapter", {
        "overrides": [{
            "target": {"document_key": "missing", "constraint_id": "missing"},
            "operation": "remove", "reason": "测试", "override_strength": "hard",
        }],
    }, volume=4, chapter=18)
    [chapter] = normalize_sources([tmp_path / "chapter.yaml"])
    with pytest.raises(OutlineError, match="override target"):
        import_outline_documents(tmp_path, tmp_path / "index", [chapter])
    stack = direct_stack([chapter], tmp_path / "chapter.yaml")
    with pytest.raises(OutlineConflictError) as error:
        resolve_outline_contract(stack)
    assert any(item["type"] == "override_target_missing" for item in error.value.conflicts)


def test_must_and_must_not_same_event_is_hard_conflict(tmp_path):
    initialize_library(tmp_path)
    source_document(tmp_path / "series.yaml", "series", {"must_not_happen": ["主角离队"]})
    source_document(tmp_path / "scene.yaml", "scene", {"must_happen": ["主角离队"]}, volume=4, chapter=18, scene=2)
    documents = normalize_sources([tmp_path / "series.yaml", tmp_path / "scene.yaml"])
    import_outline_documents(tmp_path, tmp_path / "index", documents)
    stack = get_outline_stack(
        tmp_path, tmp_path / "index", story_id="fixture-story", timeline_id="main",
        volume=4, chapter=18, scene=2,
    )
    with pytest.raises(OutlineConflictError) as error:
        resolve_outline_contract(stack)
    assert any(item["type"] == "must_vs_must_not" for item in error.value.conflicts)


def test_required_result_conflict_in_same_scope_is_hard(tmp_path):
    initialize_library(tmp_path)
    left_path = source_document(tmp_path / "left.yaml", "chapter", {"required_result": "结果甲"}, volume=4, chapter=18)
    right_path = source_document(tmp_path / "right.yaml", "chapter", {"required_result": "结果乙"}, volume=4, chapter=18)
    [left] = normalize_sources([left_path])
    [right] = normalize_sources([right_path])
    right["metadata"]["document_id"] = "right-result-v1.0"
    stack = direct_stack([left, right], left_path, right_path)
    with pytest.raises(OutlineConflictError) as error:
        resolve_outline_contract(stack)
    assert any(item["type"] == "scalar_scope_conflict" for item in error.value.conflicts)


def test_same_coordinates_are_isolated_by_timeline(tmp_path):
    initialize_library(tmp_path)
    timeline_path = tmp_path / "stories/fixture-story/registry/timelines.yaml"
    timelines = yaml.safe_load(timeline_path.read_text(encoding="utf-8"))
    timelines["timelines"].append({
        "story_id": "fixture-story", "timeline_id": "alternate", "name": "IF", "status": "alternate"
    })
    write_yaml(timeline_path, timelines)
    source_document(tmp_path / "main.yaml", "chapter", {"summary": "主线章节"}, volume=4, chapter=18)
    source_document(
        tmp_path / "alternate.yaml", "chapter", {"summary": "IF章节"},
        timeline="alternate", volume=4, chapter=18,
    )
    import_source(tmp_path, tmp_path / "main.yaml")
    import_source(tmp_path, tmp_path / "alternate.yaml")
    main = get_outline_stack(
        tmp_path, tmp_path / "index", story_id="fixture-story", timeline_id="main", volume=4, chapter=18,
    )
    alternate = get_outline_stack(
        tmp_path, tmp_path / "index", story_id="fixture-story", timeline_id="alternate", volume=4, chapter=18,
    )
    assert main.documents[0].body["outline"]["summary"] == "主线章节"
    assert alternate.documents[0].body["outline"]["summary"] == "IF章节"
    assert main.documents[0].path != alternate.documents[0].path
