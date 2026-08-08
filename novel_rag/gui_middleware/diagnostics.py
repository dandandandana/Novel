from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

import yaml

from ..runtime import RuntimeStore, _safe_child
from .contracts import DeveloperModuleView, DeveloperOverviewView, DeveloperSnapshot
from .errors import GuiMiddlewareError
from .scope_guard import ScopeGuard


class DeveloperDiagnostics:
    MODULES = (
        ("lifecycle", "Lifecycle", True, False),
        ("artifacts", "Artifacts", True, False),
        ("draft_lineage", "Draft Lineage", True, False),
        ("validation", "Validation", True, False),
        ("attempts", "Attempts / Retry", True, False),
        ("logs", "Logs", False, True),
        ("model_routing", "Prompt / Model Routing", True, True),
        ("rag_index", "RAG / Index", True, True),
        ("outline_import", "Outline Import Evidence", False, True),
        ("knowledge_import", "Knowledge Import Evidence", False, True),
        ("transactions", "Transactions", True, False),
        ("production_safety", "Production Safety", True, False),
    )
    def __init__(self, library_root: Path, *, enabled: bool = False) -> None:
        self.library_root = library_root.resolve()
        self.enabled = enabled
        self.scope = ScopeGuard(self.library_root)
        self.store = RuntimeStore(self.library_root)

    def _require_enabled(self) -> None:
        if not self.enabled:
            raise GuiMiddlewareError("DEVELOPER_MODE_REQUIRED", "开发者诊断尚未开启。")

    def get_capability(self) -> dict[str, Any]:
        self._require_enabled()
        return {"schema_version": "developer-capability-v1.0", "developer_capability_enabled": True}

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
            active_draft=dict(task["active_draft"]) if isinstance(task.get("active_draft"), Mapping) else None,
            artifact_invalidations=tuple(dict(row) for row in task.get("artifact_invalidations", []) if isinstance(row, Mapping)),
        ).as_dict()

    def get_overview(self, story_id: str, timeline_id: str) -> dict[str, Any]:
        self._require_enabled()
        self.scope.timeline(story_id, timeline_id)
        tasks = tuple(
            dict(row)
            for row in self.store.list_tasks(story_id=story_id)
            if row.get("coordinate", {}).get("timeline_id") == timeline_id
        )
        modules = tuple({
            "module_id": module_id,
            "label": label,
            "available": available,
            "lazy": True,
            "heavy": heavy,
            "reason_code": None if available else "DIAGNOSTIC_SOURCE_UNAVAILABLE",
        } for module_id, label, available, heavy in self.MODULES)
        return DeveloperOverviewView(
            story_id=story_id,
            timeline_id=timeline_id,
            tasks=tasks,
            modules=modules,
        ).as_dict()

    def get_module(self, story_id: str, timeline_id: str, task_id: str, module_id: str) -> dict[str, Any]:
        self._require_enabled()
        known = {row[0]: row for row in self.MODULES}
        if module_id not in known:
            raise GuiMiddlewareError("DEVELOPER_MODULE_UNKNOWN", "未知的开发者诊断模块。")
        task = self.scope.task(story_id, timeline_id, task_id)
        if not known[module_id][2]:
            return DeveloperModuleView(
                module_id=module_id, task_id=task_id, available=False,
                reason_code="DIAGNOSTIC_SOURCE_UNAVAILABLE",
            ).as_dict()
        artifacts = [dict(row) for row in task.get("artifacts", []) if isinstance(row, Mapping)]
        by_type = {str(row.get("artifact_type")): row for row in artifacts}
        if module_id == "lifecycle":
            checkpoints = [dict(row) for row in task.get("checkpoints", []) if isinstance(row, Mapping)]
            data = {"lifecycle": dict(task.get("lifecycle", {})), "checkpoint": checkpoints[-1] if checkpoints else None, "stop": dict(task.get("stop", {}))}
        elif module_id == "artifacts":
            data = {"artifacts": artifacts, "artifact_count": len(artifacts)}
        elif module_id == "draft_lineage":
            data = {"active_draft": task.get("active_draft"), "artifacts": [{key: row.get(key) for key in ("artifact_id", "artifact_type", "stage", "sha256", "source_artifacts", "status")} for row in artifacts], "invalidations": task.get("artifact_invalidations", [])}
        elif module_id == "validation":
            data = {"validations": [{"artifact_id": row.get("artifact_id"), "artifact_type": row.get("artifact_type"), "validation": row.get("validation"), "status": row.get("status")} for row in artifacts], "last_error": task.get("last_error")}
        elif module_id == "attempts":
            data = {"attempts": dict(task.get("attempts", {})), "last_error": task.get("last_error")}
        elif module_id == "model_routing":
            data = {"executor": dict(task.get("executor", {})), "prompt_content_loaded": False}
        elif module_id == "rag_index":
            data = {"runtime_index_allowed": task.get("safety", {}).get("runtime_index_allowed", False), "verification": by_type.get("transaction_journal", {}).get("validation")}
        elif module_id == "transactions":
            data = {"transaction_sequence": task.get("transaction_sequence", 0), "artifacts": [row for row in artifacts if row.get("artifact_type") in {"writeback_preview", "writeback_plan", "writeback_validation", "state_delta_proposal", "transaction_journal"}]}
        else:
            data = {"safety": dict(task.get("safety", {})), "lifecycle_status": task.get("lifecycle", {}).get("status"), "writeback_verification": by_type.get("transaction_journal", {}).get("validation")}
        return DeveloperModuleView(module_id=module_id, task_id=task_id, available=True, data=data).as_dict()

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
