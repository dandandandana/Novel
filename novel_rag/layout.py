from __future__ import annotations

import re
from pathlib import Path


LAYOUT_VERSION = "2.0"
SHARED_STORY_ID = "__shared__"
SHARED_TIMELINE_ID = "global"

STORY_DATA_DIRS = (
    "canon",
    "reference",
    "history",
    "outline",
    "character-state",
    "world-state",
    "feedback",
)

SYSTEM_DIRS = (
    "rules",
    "judgment",
    "generator",
    "audit",
    "style-audit",
)

STORY_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")
OUTLINE_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
OUTLINE_LEVELS = ("series", "volume", "chapter", "scene")
PLANNING_ARTIFACT_FILES = (
    "planning-request.yaml",
    "outline-stack.yaml",
    "resolved-outline-contract.yaml",
    "retrieved-context.yaml",
    "ruler-input.yaml",
    "execution-contract.yaml",
    "writing-context.yaml",
    "judgment-input.yaml",
    "generation-plan.yaml",
    "planning-validation.yaml",
)

GENERATOR_ARTIFACT_FILES = (
    "generator-input.yaml",
    "generator-module-selection.yaml",
    "skeleton-draft.md",
    "rendered-draft.md",
    "draft-coverage.yaml",
    "skeleton-validation.yaml",
    "rendering-validation.yaml",
    "generator-stage.yaml",
)

AUDIT_ARTIFACT_FILES = (
    "audit-input.yaml",
    "audit-module-selection.yaml",
    "audit-report.yaml",
    "revision-plan.yaml",
    "audit-stage.yaml",
)


def registry_root(library_root: Path) -> Path:
    return library_root / "registry"


def shared_root(library_root: Path) -> Path:
    return library_root / "shared"


def shared_registry_root(library_root: Path) -> Path:
    return shared_root(library_root) / "registry"


def stories_root(library_root: Path) -> Path:
    return library_root / "stories"


def story_root(library_root: Path, story_id: str) -> Path:
    validate_story_id(story_id)
    return stories_root(library_root) / story_id


def story_registry_root(library_root: Path, story_id: str) -> Path:
    return story_root(library_root, story_id) / "registry"


def story_outline_root(library_root: Path, story_id: str) -> Path:
    return story_root(library_root, story_id) / "outline"


def story_reference_root(library_root: Path, story_id: str) -> Path:
    """Return the formal, searchable, non-canonical Reference slot."""
    return story_root(library_root, story_id) / "reference"


def knowledge_runtime_root(
    library_root: Path,
    *,
    story_id: str | None = None,
    shared: bool = False,
) -> Path:
    """Return a non-indexable runtime root for Knowledge imports."""
    if shared:
        if story_id is not None:
            raise ValueError("shared Knowledge runtime 不能同时提供 story_id")
        return shared_root(library_root) / "runtime" / "knowledge-imports"
    if story_id is None:
        raise ValueError("story Knowledge runtime 必须提供 story_id")
    return story_runtime_root(library_root, story_id) / "knowledge-imports"


def story_runtime_root(library_root: Path, story_id: str) -> Path:
    return story_root(library_root, story_id) / "runtime"


def planning_current_task_root(library_root: Path, story_id: str) -> Path:
    return story_runtime_root(library_root, story_id) / "current-task"


def runtime_tasks_root(library_root: Path, story_id: str) -> Path:
    """Return the task-oriented Runtime root without changing current-task compatibility."""
    return story_runtime_root(library_root, story_id) / "tasks"


def runtime_task_root(library_root: Path, story_id: str, task_id: str) -> Path:
    validate_story_id(story_id)
    if not task_id or any(part in task_id for part in ("/", "\\", "..")):
        raise ValueError("task_id 不能包含路径片段")
    return runtime_tasks_root(library_root, story_id) / task_id


def planning_artifact_path(library_root: Path, story_id: str, filename: str) -> Path:
    if filename not in PLANNING_ARTIFACT_FILES:
        raise ValueError(f"无效 Planning runtime artifact: {filename!r}")
    return planning_current_task_root(library_root, story_id) / filename


def generator_artifact_path(library_root: Path, story_id: str, filename: str) -> Path:
    if filename not in GENERATOR_ARTIFACT_FILES:
        raise ValueError(f"Invalid Generator runtime artifact: {filename!r}")
    return planning_current_task_root(library_root, story_id) / filename


def audit_artifact_path(library_root: Path, story_id: str, filename: str) -> Path:
    if filename not in AUDIT_ARTIFACT_FILES:
        raise ValueError(f"Invalid Audit runtime artifact: {filename!r}")
    return planning_current_task_root(library_root, story_id) / filename


def outline_document_path(
    library_root: Path,
    story_id: str,
    outline_level: str,
    *,
    timeline_id: str = "main",
    volume: int | None = None,
    chapter: int | None = None,
    scene: int | None = None,
    outline_id: str = "main",
) -> Path:
    """Return the only canonical active path for an Outline coordinate."""
    if outline_level not in OUTLINE_LEVELS:
        raise ValueError(f"无效 outline_level: {outline_level!r}")
    if not timeline_id or any(part in timeline_id for part in ("/", "\\", "..")):
        raise ValueError("timeline_id 不能包含路径片段")
    root = story_outline_root(library_root, story_id)
    if timeline_id != "main":
        root = root / "timelines" / timeline_id
    if outline_level == "series":
        validate_outline_id(outline_id)
        return root / "series" / f"{outline_id}.yaml"
    if volume is None or volume < 0:
        raise ValueError(f"{outline_level} outline 必须提供非负 volume")
    volume_name = f"volume-{volume:02d}"
    if outline_level == "volume":
        return root / "volumes" / f"{volume_name}.yaml"
    if chapter is None or chapter < 0:
        raise ValueError(f"{outline_level} outline 必须提供非负 chapter")
    chapter_name = f"chapter-{chapter:03d}"
    if outline_level == "chapter":
        return root / "chapters" / volume_name / f"{chapter_name}.yaml"
    if scene is None or scene < 0:
        raise ValueError("scene outline 必须提供非负 scene")
    return root / "scenes" / volume_name / chapter_name / f"scene-{scene:03d}.yaml"


def outline_deprecated_path(active_path: Path, version: str) -> Path:
    return active_path.parent / "deprecated" / f"{active_path.stem}-v{version}{active_path.suffix}"


def index_root(library_root: Path) -> Path:
    return library_root / "index"


def shared_index_path(index_directory: Path) -> Path:
    return index_directory / "shared.db"


def story_index_path(index_directory: Path, story_id: str) -> Path:
    validate_story_id(story_id)
    return index_directory / "stories" / f"{story_id}.db"


def validate_story_id(story_id: str) -> None:
    if not STORY_ID_PATTERN.fullmatch(story_id):
        raise ValueError("story_id 只能使用小写字母、数字和连字符，且必须以字母或数字开头")


def validate_outline_id(outline_id: str) -> None:
    if not OUTLINE_ID_PATTERN.fullmatch(outline_id):
        raise ValueError("outline_id 只能使用字母、数字、点、下划线和连字符")


def relative_parts(library_root: Path, path: Path) -> tuple[str, ...]:
    return path.resolve().relative_to(library_root.resolve()).parts


def classify_document_path(library_root: Path, path: Path) -> tuple[str, str | None]:
    parts = relative_parts(library_root, path)
    if len(parts) >= 2 and parts[0] == "shared" and parts[1] in SYSTEM_DIRS:
        return "shared", None
    if len(parts) >= 3 and parts[0] == "stories":
        story_id = parts[1]
        if parts[2] in STORY_DATA_DIRS or parts[2] == "system-overrides":
            return "story", story_id
    return "unknown", None
