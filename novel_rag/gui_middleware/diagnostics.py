from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

import yaml

from ..runtime import RuntimeStore, _safe_child
from .contracts import DeveloperSnapshot
from .errors import GuiMiddlewareError
from .scope_guard import ScopeGuard


class DeveloperDiagnostics:
    def __init__(self, library_root: Path, *, enabled: bool = False) -> None:
        self.library_root = library_root.resolve()
        self.enabled = enabled
        self.scope = ScopeGuard(self.library_root)
        self.store = RuntimeStore(self.library_root)

    def _require_enabled(self) -> None:
        if not self.enabled:
            raise GuiMiddlewareError("DEVELOPER_MODE_REQUIRED", "开发者诊断尚未开启。")

    def get_developer_snapshot(self, story_id: str, timeline_id: str, task_id: str) -> dict[str, Any]:
        self._require_enabled()
        task = self.scope.task(story_id, timeline_id, task_id)
        checkpoints = [row for row in task.get("checkpoints", []) if isinstance(row, Mapping)]
        return DeveloperSnapshot(
            task_id=task_id,
            lifecycle=dict(task.get("lifecycle", {})),
            attempts=dict(task.get("attempts", {})),
            checkpoint=dict(checkpoints[-1]) if checkpoints else None,
            artifacts=tuple(dict(row) for row in task.get("artifacts", []) if isinstance(row, Mapping)),
            last_error=dict(task["last_error"]) if isinstance(task.get("last_error"), Mapping) else None,
            safety=dict(task.get("safety", {})),
        ).as_dict()

    def get_raw_artifact(self, story_id: str, timeline_id: str, task_id: str, artifact_id: str) -> dict[str, Any]:
        self._require_enabled()
        task = self.scope.task(story_id, timeline_id, task_id)
        record = self.scope.artifact(story_id, timeline_id, task_id, artifact_id)
        root = self.store.task_root(story_id, task_id)
        path = _safe_child(root / str(record["path"]), root)
        data = path.read_text(encoding="utf-8")
        if path.suffix in {".yaml", ".yml"}:
            content: Any = yaml.safe_load(data)
        elif path.suffix == ".json":
            content = json.loads(data)
        else:
            content = data
        return {
            "schema_version": "developer-artifact-v1.0",
            "task_id": task["task_id"],
            "artifact_id": record["artifact_id"],
            "artifact_type": record["artifact_type"],
            "sha256": record["sha256"],
            "content": content,
        }

