from __future__ import annotations

import hashlib
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "outline"
PRODUCTION_STORY = ROOT / "novel-rag" / "stories" / "overturned-world-fujimaru"
TEMP_PARENT = ROOT / ".outline-mvp-temp"
sys.path.insert(0, str(ROOT))

from novel_rag.scaffold import create_story


def write_yaml(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(value, allow_unicode=True, sort_keys=False), encoding="utf-8")


def snapshot(roots: list[Path]) -> dict[str, tuple[int, int, str]]:
    result: dict[str, tuple[int, int, str]] = {}
    for root in roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*")):
            if path.is_file():
                result[str(path.resolve())] = (
                    path.stat().st_size,
                    path.stat().st_mtime_ns,
                    hashlib.sha256(path.read_bytes()).hexdigest(),
                )
    return result


def initialize_library(library: Path, stories: list[str]) -> None:
    write_yaml(library / "registry/layout.yaml", {"layout_version": "2.0"})
    write_yaml(library / "registry/stories.yaml", {"stories": []})
    write_yaml(library / "shared/registry/module-defaults.yaml", {"modules": []})
    write_yaml(library / "shared/registry/version-map.yaml", {"versions": []})
    for story in stories:
        create_story(library, story_id=story, title=story)


def run_cli(library: Path, *args: str, expected: int = 0) -> dict:
    index = library / "index"
    completed = subprocess.run(
        [sys.executable, "-m", "novel_rag.cli", "--library", str(library), "--index", str(index), *args],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT), "TEMP": str(TEMP_PARENT), "TMP": str(TEMP_PARENT)},
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if completed.returncode != expected:
        raise AssertionError(
            f"CLI exit={completed.returncode} expected={expected}\nSTDOUT:\n{completed.stdout}\nSTDERR:\n{completed.stderr}"
        )
    return yaml.safe_load(completed.stdout) or {}


def structured_outline(path: Path, story: str, level: str, outline: dict, **coords) -> Path:
    metadata = {
        "story_id": story, "timeline_id": coords.pop("timeline_id", "main"),
        "document_type": "outline", "outline_level": level,
        "title": coords.pop("title", "相同标题"), **coords,
    }
    if level == "series":
        metadata["outline_id"] = "main"
    write_yaml(path, {"metadata": metadata, "outline": outline})
    return path


def import_structured(library: Path, source: Path) -> dict:
    return run_cli(library, "outline", "import", str(source))


def count_documents(database: Path) -> int:
    connection = sqlite3.connect(database)
    try:
        return int(connection.execute("SELECT COUNT(*) FROM documents").fetchone()[0])
    finally:
        connection.close()


def main() -> None:
    TEMP_PARENT.mkdir(parents=True, exist_ok=True)
    production_before = snapshot([
        PRODUCTION_STORY / "character-state", PRODUCTION_STORY / "world-state", PRODUCTION_STORY / "history"
    ])
    with tempfile.TemporaryDirectory(prefix="outline-mvp-acceptance-", dir=TEMP_PARENT) as temp_name:
        library = Path(temp_name) / "novel-rag"
        stories = ["independent-story", "multi-story", "override-story", "conflict-story", "timeline-story", "other-story"]
        initialize_library(library, stories)
        fixture_protected = [
            library / "stories" / story / kind
            for story in stories for kind in ("character-state", "world-state", "history")
        ]
        fixture_before = snapshot(fixture_protected)

        # 1. Four independent natural-language files.
        validation = run_cli(library, "outline", "validate", str(FIXTURES / "chapter-natural.txt"),
                             "--story-id", "independent-story", "--timeline-id", "main", "--level", "chapter", "--volume", "4", "--chapter", "18")
        assert validation["outline_validation"]["valid"] is True
        run_cli(library, "outline", "import", str(FIXTURES / "series-natural.txt"),
                "--story-id", "independent-story", "--timeline-id", "main", "--level", "series")
        run_cli(library, "outline", "import", str(FIXTURES / "volume-natural.md"),
                "--story-id", "independent-story", "--timeline-id", "main", "--level", "volume", "--volume", "4")
        run_cli(library, "outline", "import", str(FIXTURES / "chapter-natural.txt"),
                "--story-id", "independent-story", "--timeline-id", "main", "--level", "chapter", "--volume", "4", "--chapter", "18")
        run_cli(library, "outline", "import", str(FIXTURES / "scene-natural.txt"),
                "--story-id", "independent-story", "--timeline-id", "main", "--level", "scene", "--volume", "4", "--chapter", "18", "--scene", "2")
        stack = run_cli(library, "outline", "stack", "--story-id", "independent-story", "--timeline-id", "main", "--volume", "4", "--chapter", "18", "--scene", "2")
        assert [item["outline_level"] for item in stack["outline_stack"]["sources"]] == ["series", "volume", "chapter", "scene"]

        # 2. One file, four layers, one transaction.
        multi = run_cli(library, "outline", "import", str(FIXTURES / "multi-level.md"),
                        "--story-id", "multi-story", "--timeline-id", "main")
        assert len(multi["outline_import"]["create"]) == 4

        # 3. Idempotent no-op and stable index document count.
        database = library / "index/stories/independent-story.db"
        before_count = count_documents(database)
        again = run_cli(library, "outline", "import", str(FIXTURES / "chapter-natural.txt"),
                        "--story-id", "independent-story", "--timeline-id", "main", "--level", "chapter", "--volume", "4", "--chapter", "18")
        assert len(again["outline_import"]["unchanged"]) == 1
        assert count_documents(database) == before_count

        # 4. Dry-run changes neither files nor DB metadata/hash/mtime.
        dry_source = structured_outline(Path(temp_name) / "dry.yaml", "independent-story", "chapter", {"summary": "dry"}, volume=4, chapter=19)
        dry_before = snapshot([library])
        dry = run_cli(library, "outline", "import", str(dry_source), "--dry-run")
        assert dry["outline_import"]["dry_run"] is True
        assert snapshot([library]) == dry_before

        # 5. Series forbidden reveal survives empty lower levels.
        resolved = run_cli(library, "outline", "resolve", "--story-id", "multi-story", "--timeline-id", "main", "--volume", "4", "--chapter", "18", "--scene", "2")
        forbidden = resolved["resolved_outline_contract"]["forbidden_reveals"]
        assert [item["content"] for item in forbidden] == ["黑幕的真实姓名"]
        assert forbidden[0]["source_trace"][0]["outline_level"] == "series"

        # 6. Chapter explicitly overrides a volume ordinary constraint.
        series_path = structured_outline(Path(temp_name) / "override-series.yaml", "override-story", "series", {"summary": "override"})
        volume_path = structured_outline(Path(temp_name) / "override-volume.yaml", "override-story", "volume", {"should_happen": ["旧阶段目标"]}, volume=4)
        import_structured(library, series_path)
        import_structured(library, volume_path)
        volume_doc = yaml.safe_load((library / "stories/override-story/outline/volumes/volume-04.yaml").read_text(encoding="utf-8"))
        target = volume_doc["outline"]["should_happen"][0]
        chapter_path = structured_outline(Path(temp_name) / "override-chapter.yaml", "override-story", "chapter", {
            "overrides": [{
                "override_id": "acceptance-override",
                "target": {"document_key": volume_doc["metadata"]["document_key"], "constraint_id": target["constraint_id"]},
                "operation": "replace", "replacement": {"content": "新阶段目标"},
                "reason": "验收显式覆盖", "override_strength": "normal",
            }]
        }, volume=4, chapter=18)
        import_structured(library, chapter_path)
        override_resolved = run_cli(library, "outline", "resolve", "--story-id", "override-story", "--timeline-id", "main", "--volume", "4", "--chapter", "18")
        assert [item["content"] for item in override_resolved["resolved_outline_contract"]["should_happen"]] == ["新阶段目标"]
        assert override_resolved["resolved_outline_contract"]["override_log"]

        # 7. Implicit hard conflict blocks resolve.
        conflict_series = structured_outline(Path(temp_name) / "conflict-series.yaml", "conflict-story", "series", {"must_not_happen": ["主角离队"]})
        conflict_scene = structured_outline(Path(temp_name) / "conflict-scene.yaml", "conflict-story", "scene", {"must_happen": ["主角离队"]}, volume=4, chapter=18, scene=2)
        import_structured(library, conflict_series)
        import_structured(library, conflict_scene)
        conflict = run_cli(library, "outline", "resolve", "--story-id", "conflict-story", "--timeline-id", "main", "--volume", "4", "--chapter", "18", "--scene", "2", expected=1)
        assert any(item["type"] == "must_vs_must_not" for item in conflict["conflicts"])

        # 8. Same coordinate, separate timelines.
        timeline_registry = library / "stories/timeline-story/registry/timelines.yaml"
        timeline_data = yaml.safe_load(timeline_registry.read_text(encoding="utf-8"))
        timeline_data["timelines"].append({"story_id": "timeline-story", "timeline_id": "alternate", "name": "IF", "status": "alternate"})
        write_yaml(timeline_registry, timeline_data)
        main_chapter = structured_outline(Path(temp_name) / "timeline-main.yaml", "timeline-story", "chapter", {"summary": "main_marker"}, volume=4, chapter=18)
        alternate_chapter = structured_outline(Path(temp_name) / "timeline-alt.yaml", "timeline-story", "chapter", {"summary": "alternate_marker"}, timeline_id="alternate", volume=4, chapter=18)
        import_structured(library, main_chapter)
        import_structured(library, alternate_chapter)
        main_stack = run_cli(library, "outline", "stack", "--story-id", "timeline-story", "--timeline-id", "main", "--volume", "4", "--chapter", "18")
        alt_stack = run_cli(library, "outline", "stack", "--story-id", "timeline-story", "--timeline-id", "alternate", "--volume", "4", "--chapter", "18")
        assert main_stack["outline_stack"]["sources"][-1]["document_id"] != alt_stack["outline_stack"]["sources"][-1]["document_id"]

        # 9. Same title/coordinate, separate story databases.
        other_chapter = structured_outline(Path(temp_name) / "other-story.yaml", "other-story", "chapter", {"summary": "other_story_marker"}, volume=4, chapter=18)
        import_structured(library, other_chapter)
        other_stack = run_cli(library, "outline", "stack", "--story-id", "other-story", "--timeline-id", "main", "--volume", "4", "--chapter", "18")
        assert other_stack["outline_stack"]["sources"][-1]["document_id"] not in {
            item["document_id"] for item in main_stack["outline_stack"]["sources"]
        }

        # 10. History/state trees remain byte-for-byte and mtime identical.
        assert snapshot(fixture_protected) == fixture_before

        print("scenario_1_independent_files=PASS")
        print("scenario_2_multilevel_transaction=PASS")
        print("scenario_3_idempotent_noop=PASS")
        print("scenario_4_dry_run_zero_write=PASS")
        print("scenario_5_forbidden_inheritance=PASS")
        print("scenario_6_explicit_override=PASS")
        print("scenario_7_hard_conflict=PASS")
        print("scenario_8_timeline_isolation=PASS")
        print("scenario_9_story_isolation=PASS")
        print("scenario_10_state_history_protection=PASS")

    production_after = snapshot([
        PRODUCTION_STORY / "character-state", PRODUCTION_STORY / "world-state", PRODUCTION_STORY / "history"
    ])
    if production_after != production_before:
        raise AssertionError("production history/state changed during Outline MVP acceptance")
    print("production_protected_trees=UNCHANGED")


if __name__ == "__main__":
    main()
