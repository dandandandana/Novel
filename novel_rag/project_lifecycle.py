from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping

import yaml

from .documents import read_yaml_mapping, registered_story_ids
from .file_lock import LockConflict, advisory_lock
from .index import rebuild_scope_index_atomically
from .layout import STORY_DATA_DIRS, SYSTEM_DIRS, story_index_path, story_root
from .scaffold import create_story


PROJECT_STATES = {"CREATED", "INITIALIZING", "INITIALIZATION_FAILED", "VERIFYING", "READY"}
_LOGICAL_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_WINDOWS_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_ERROR_MESSAGES = {
    "PROJECT_ID_INVALID": "Project identity or request fields are invalid.",
    "PROJECT_ALREADY_EXISTS": "The requested story already exists.",
    "PROJECT_INITIALIZATION_CONFLICT": "Another project initialization currently owns this scope.",
    "PROJECT_REGISTRY_FAILURE": "Project registry initialization did not complete.",
    "PROJECT_TIMELINE_INITIALIZATION_FAILURE": "Initial timeline creation did not complete.",
    "PROJECT_INDEX_INITIALIZATION_FAILURE": "Project index initialization did not complete.",
    "PROJECT_VERIFICATION_FAILED": "Project readiness verification failed.",
    "PROJECT_INITIALIZATION_INCOMPLETE": "Project initialization did not complete.",
    "COMMAND_ID_REUSE_CONFLICT": "The command_id was already used with a different request.",
}


class ProjectLifecycleError(RuntimeError):
    def __init__(self, code: str, message: str, *, recoverable: bool = False, initialization_id: str | None = None):
        super().__init__(message)
        self.code = code
        self.recoverable = recoverable
        self.initialization_id = initialization_id

    def as_dict(self) -> dict[str, Any]:
        return {
            "error": {
                "code": self.code,
                "message": str(self),
                "recoverable": self.recoverable,
                "initialization_id": self.initialization_id,
            }
        }


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _request_hash(request: Mapping[str, Any]) -> str:
    payload = json.dumps(request, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _initialization_id(command_id: str) -> str:
    return f"project-init-{hashlib.sha256(command_id.encode('utf-8')).hexdigest()[:24]}"


def _validate_logical_id(value: str, *, field: str, reserved: set[str]) -> str:
    value = value.strip()
    if not _LOGICAL_ID.fullmatch(value) or value in reserved or value.rstrip(". ").lower() in _WINDOWS_RESERVED:
        raise ProjectLifecycleError("PROJECT_ID_INVALID", f"{field} is not a safe logical identifier")
    return value


def _safe_error_message(code: str) -> str:
    return _ERROR_MESSAGES.get(code, "Project initialization failed.")


class ProjectInitializationStore:
    def __init__(self, library_root: Path, receipt_root: Path | None = None) -> None:
        self.root = (receipt_root or (library_root / "runtime" / "project-initializations")).resolve()

    def path(self, initialization_id: str) -> Path:
        if not re.fullmatch(r"project-init-[a-f0-9]{24}", initialization_id):
            raise ProjectLifecycleError("PROJECT_ID_INVALID", "invalid initialization_id")
        return self.root / f"{initialization_id}.yaml"

    def load(self, initialization_id: str) -> dict[str, Any]:
        path = self.path(initialization_id)
        if not path.is_file():
            raise ProjectLifecycleError("PROJECT_INITIALIZATION_INCOMPLETE", "project initialization was not found")
        value = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(value, dict):
            raise ProjectLifecycleError("PROJECT_INITIALIZATION_INCOMPLETE", "project initialization receipt is invalid")
        return value

    def save(self, receipt: Mapping[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.path(str(receipt["initialization_id"]))
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_text(yaml.safe_dump(dict(receipt), allow_unicode=True, sort_keys=False), encoding="utf-8")
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    def find_by_story(self, story_id: str) -> dict[str, Any] | None:
        if not self.root.is_dir():
            return None
        matches: list[dict[str, Any]] = []
        for path in self.root.glob("project-init-*.yaml"):
            value = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            if isinstance(value, dict) and value.get("story_id") == story_id:
                matches.append(value)
        return sorted(matches, key=lambda item: str(item.get("updated_at", "")))[-1] if matches else None

    @contextmanager
    def lock(self, initialization_id: str) -> Iterator[None]:
        self.root.mkdir(parents=True, exist_ok=True)
        lock_path = self.path(initialization_id).with_suffix(".lock")
        try:
            with advisory_lock(lock_path):
                yield
        except LockConflict as exc:
            raise ProjectLifecycleError(
                "PROJECT_INITIALIZATION_CONFLICT", "project initialization is already running", recoverable=True,
                initialization_id=initialization_id,
            ) from exc

    @contextmanager
    def story_lock(self, story_id: str) -> Iterator[None]:
        self.root.mkdir(parents=True, exist_ok=True)
        lock_path = self.root / f".story-{story_id}.lock"
        try:
            with advisory_lock(lock_path):
                yield
        except LockConflict as exc:
            raise ProjectLifecycleError(
                "PROJECT_INITIALIZATION_CONFLICT", "another initialization owns this story_id", recoverable=True
            ) from exc


class ProjectLifecycleService:
    """Deterministic owner of project initialization; it does not own writing lifecycle state."""

    def __init__(
        self,
        library_root: Path,
        *,
        index_directory: Path | None = None,
        receipt_root: Path | None = None,
        fault_injector: Callable[[str], None] | None = None,
    ) -> None:
        self.library_root = library_root.resolve()
        self.index_directory = (index_directory or (self.library_root / "index")).resolve()
        self.store = ProjectInitializationStore(self.library_root, receipt_root)
        self.fault_injector = fault_injector

    def create(self, request: Mapping[str, Any]) -> dict[str, Any]:
        normalized = self._normalize(request)
        initialization_id = _initialization_id(normalized["command_id"])
        digest = _request_hash(normalized)
        path = self.store.path(initialization_id)
        if path.exists():
            receipt = self.store.load(initialization_id)
            if receipt.get("request_sha256") != digest:
                raise ProjectLifecycleError(
                    "COMMAND_ID_REUSE_CONFLICT", "command_id was already used with a different request",
                    initialization_id=initialization_id,
                )
            if receipt.get("state") in {"INITIALIZATION_FAILED", "CREATED", "INITIALIZING", "VERIFYING"}:
                return self.retry(initialization_id)
            return self._public(receipt)

        story_id = normalized["project"]["story_id"]
        if story_id in registered_story_ids(self.library_root) or story_root(self.library_root, story_id).exists():
            raise ProjectLifecycleError("PROJECT_ALREADY_EXISTS", "story_id already exists")
        receipt = {
            "schema_version": "project-lifecycle-v0.1",
            "initialization_id": initialization_id,
            "command_id": normalized["command_id"],
            "request_sha256": digest,
            "request": normalized,
            "story_id": story_id,
            "timeline_id": normalized["project"]["initial_timeline_id"],
            "state": "CREATED",
            "current_step": "request_recorded",
            "failure": None,
            "verification": {},
            "events": [{"at": _now(), "state": "CREATED", "step": "request_recorded"}],
            "created_at": _now(),
            "updated_at": _now(),
        }
        self.store.save(receipt)
        return self._run(receipt)

    def get(self, initialization_id: str) -> dict[str, Any]:
        return self._public(self.store.load(initialization_id))

    def retry(self, initialization_id: str) -> dict[str, Any]:
        receipt = self.store.load(initialization_id)
        if receipt.get("state") == "READY":
            return self._public(receipt)
        return self._run(receipt)

    def _run(self, receipt: dict[str, Any]) -> dict[str, Any]:
        initialization_id = str(receipt["initialization_id"])
        with self.store.lock(initialization_id):
            with self.store.story_lock(str(receipt["story_id"])):
                return self._run_locked(receipt)

    def _run_locked(self, receipt: dict[str, Any]) -> dict[str, Any]:
        initialization_id = str(receipt["initialization_id"])
        try:
                self._transition(receipt, "INITIALIZING", "inspecting_existing_evidence")
                request = receipt["request"]["project"]
                story_id = str(receipt["story_id"])
                timeline_id = str(receipt["timeline_id"])
                root = story_root(self.library_root, story_id)
                registered = story_id in registered_story_ids(self.library_root)
                marker = root / ".project-initialization.yaml"
                marker_value = read_yaml_mapping(marker)
                owns_scope = marker_value.get("initialization_id") == initialization_id
                if root.exists() and not registered:
                    if not owns_scope:
                        raise ProjectLifecycleError(
                            "PROJECT_INITIALIZATION_CONFLICT", "unregistered story scope has unknown ownership"
                        )
                    # Remove only a partial scope carrying this receipt's ownership marker.
                    shutil.rmtree(root)
                elif registered and not root.is_dir():
                    raise ProjectLifecycleError("PROJECT_INITIALIZATION_INCOMPLETE", "registered project has no story scope")
                elif registered and not owns_scope and receipt.get("state") != "READY":
                    raise ProjectLifecycleError("PROJECT_ALREADY_EXISTS", "story_id is owned by another initialization")
                if not registered:
                    self._transition(receipt, "INITIALIZING", "creating_story_scope")

                    def hook(step: str) -> None:
                        if step == "story_layout_created":
                            marker.write_text(
                                yaml.safe_dump({
                                    "initialization_id": initialization_id,
                                    "request_sha256": receipt["request_sha256"],
                                }, sort_keys=False),
                                encoding="utf-8",
                            )
                        self._transition(receipt, "INITIALIZING", step)
                        point = "during_registry_update" if step == "story_registry_updating" else f"after_{step}"
                        self._inject(point)

                    create_story(
                        self.library_root,
                        story_id=story_id,
                        title=str(request["title"]),
                        timeline_id=timeline_id,
                        timeline_name=str(request["initial_timeline_name"]),
                        language=str(request["language"]),
                        inherit_shared=bool(request["inherit_shared"]),
                        step_hook=hook,
                    )
                self._transition(receipt, "INITIALIZING", "initializing_story_index")
                index_path = story_index_path(self.index_directory, story_id)
                if not self._story_index_valid(index_path):
                    self._inject("during_index_initialization")
                    rebuild_scope_index_atomically(self.index_directory, [], story_id=story_id)
                self._inject("after_index_initialized")
                self._transition(receipt, "VERIFYING", "verifying_project")
                self._inject("during_verification")
                verification = self._verify(story_id, timeline_id)
                receipt["verification"] = verification
                self.store.save(receipt)
                self._inject("after_verification")
                if not all(verification.values()):
                    raise ProjectLifecycleError("PROJECT_VERIFICATION_FAILED", "project readiness verification failed", recoverable=True)
                self._transition(receipt, "READY", "ready")
                marker.unlink(missing_ok=True)
                return self._public(receipt)
        except ProjectLifecycleError as exc:
            self._fail(receipt, exc.code, str(exc), exc.recoverable)
            raise ProjectLifecycleError(
                exc.code, _safe_error_message(exc.code), recoverable=exc.recoverable,
                initialization_id=initialization_id,
            ) from exc
        except Exception as exc:
            code = self._classify_failure(str(receipt.get("current_step", "")))
            self._fail(receipt, code, str(exc), True)
            raise ProjectLifecycleError(
                code, _safe_error_message(code), recoverable=True, initialization_id=initialization_id
            ) from exc

    def _verify(self, story_id: str, timeline_id: str) -> dict[str, bool]:
        root = story_root(self.library_root, story_id)
        catalog_ok = story_id in registered_story_ids(self.library_root)
        timelines = read_yaml_mapping(root / "registry" / "timelines.yaml").get("timelines", [])
        timeline_ok = any(
            isinstance(row, Mapping) and row.get("story_id") == story_id and row.get("timeline_id") == timeline_id
            for row in timelines if isinstance(timelines, list)
        )
        layout_ok = all((root / name).is_dir() for name in STORY_DATA_DIRS) and all(
            (root / "system-overrides" / name).is_dir() for name in SYSTEM_DIRS
        )
        registry_ok = all((root / "registry" / name).is_file() for name in (
            "timelines.yaml", "character-variants.yaml", "aliases.yaml", "version-map.yaml", "module-map.yaml"
        ))
        index_path = story_index_path(self.index_directory, story_id)
        index_ok = self._story_index_valid(index_path)
        return {
            "story_registered": catalog_ok,
            "timeline_owned_by_story": timeline_ok,
            "layout_complete": layout_ok,
            "registry_complete": registry_ok,
            "story_index_valid": index_ok,
            "open_project_query_valid": catalog_ok and timeline_ok and registry_ok,
            "bookshelf_projection_valid": catalog_ok,
        }

    @staticmethod
    def _story_index_valid(index_path: Path) -> bool:
        if not index_path.is_file():
            return False
        try:
            connection = sqlite3.connect(f"{index_path.resolve().as_uri()}?mode=ro", uri=True)
            try:
                tables = {row[0] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type IN ('table','view')"
                )}
            finally:
                connection.close()
            return {"documents", "chunks"}.issubset(tables)
        except sqlite3.Error:
            return False

    def _normalize(self, request: Mapping[str, Any]) -> dict[str, Any]:
        command_id = str(request.get("command_id", "")).strip()
        if not command_id or len(command_id) > 128 or any(part in command_id for part in ("/", "\\", "..")):
            raise ProjectLifecycleError("PROJECT_ID_INVALID", "command_id is invalid")
        project = request.get("project")
        if not isinstance(project, Mapping):
            raise ProjectLifecycleError("PROJECT_ID_INVALID", "project is required")
        title = str(project.get("title", "")).strip()
        if not title or len(title) > 200:
            raise ProjectLifecycleError("PROJECT_ID_INVALID", "title is invalid")
        story_id = _validate_logical_id(str(project.get("story_id", "")), field="story_id", reserved={"shared", "__shared__"})
        timeline_id = _validate_logical_id(
            str(project.get("initial_timeline_id", "main")), field="timeline_id", reserved={"global", "__shared__"}
        )
        return {
            "command_id": command_id,
            "project": {
                "title": title,
                "story_id": story_id,
                "description": str(project.get("description", "")).strip()[:2000],
                "initial_timeline_id": timeline_id,
                "initial_timeline_name": str(project.get("initial_timeline_name", "主时间线")).strip() or "主时间线",
                "language": str(project.get("language", "zh-CN")).strip() or "zh-CN",
                "inherit_shared": bool(project.get("inherit_shared", True)),
            },
        }

    def _transition(self, receipt: dict[str, Any], state: str, step: str) -> None:
        if state not in PROJECT_STATES:
            raise ValueError(f"invalid project state: {state}")
        receipt.update({"state": state, "current_step": step, "failure": None, "updated_at": _now()})
        receipt.setdefault("events", []).append({"at": receipt["updated_at"], "state": state, "step": step})
        self.store.save(receipt)

    def _fail(self, receipt: dict[str, Any], code: str, message: str, recoverable: bool) -> None:
        receipt.update({
            "state": "INITIALIZATION_FAILED",
            "failure": {
                "code": code,
                "message": _safe_error_message(code),
                "recoverable": recoverable,
                "developer_detail": message,
            },
            "updated_at": _now(),
        })
        receipt.setdefault("events", []).append({"at": receipt["updated_at"], "state": receipt["state"], "step": receipt.get("current_step"), "code": code})
        self.store.save(receipt)

    def _inject(self, point: str) -> None:
        if self.fault_injector:
            self.fault_injector(point)

    @staticmethod
    def _classify_failure(step: str) -> str:
        if "index" in step:
            return "PROJECT_INDEX_INITIALIZATION_FAILURE"
        if "verif" in step:
            return "PROJECT_VERIFICATION_FAILED"
        if "timeline" in step:
            return "PROJECT_TIMELINE_INITIALIZATION_FAILURE"
        if "regist" in step:
            return "PROJECT_REGISTRY_FAILURE"
        return "PROJECT_INITIALIZATION_INCOMPLETE"

    @staticmethod
    def _public(receipt: Mapping[str, Any]) -> dict[str, Any]:
        value = {key: receipt.get(key) for key in (
            "schema_version", "initialization_id", "command_id", "story_id", "timeline_id", "state",
            "current_step", "failure", "verification", "created_at", "updated_at",
        )}
        failure = value.get("failure")
        if isinstance(failure, Mapping):
            value["failure"] = {key: failure.get(key) for key in ("code", "message", "recoverable")}
        project = receipt.get("request", {}).get("project", {}) if isinstance(receipt.get("request"), Mapping) else {}
        value["title"] = project.get("title")
        value["description"] = project.get("description")
        value["capabilities"] = {
            "retry_project_initialization": bool(
                receipt.get("state") == "INITIALIZATION_FAILED"
                and isinstance(failure, Mapping)
                and failure.get("recoverable")
            )
        }
        return value


def project_initialization_status(library_root: Path, story_id: str) -> dict[str, Any] | None:
    receipt = ProjectInitializationStore(library_root.resolve()).find_by_story(story_id)
    if receipt is None:
        return None
    failure = receipt.get("failure")
    return {
        "initialization_id": receipt.get("initialization_id"),
        "state": receipt.get("state"),
        "failure": (
            {key: failure.get(key) for key in ("code", "message", "recoverable")}
            if isinstance(failure, Mapping) else None
        ),
        "ready_to_open": receipt.get("state") == "READY",
    }
