from __future__ import annotations

import codecs
import hashlib
import io
import os
import re
import shutil
import stat
import time
import unicodedata
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, BinaryIO, Callable, Mapping

import yaml

from .documents import registry_values
from .file_lock import LockConflict, advisory_lock
from .layout import SHARED_STORY_ID, SHARED_TIMELINE_ID, shared_root, story_runtime_root
from .project_lifecycle import project_initialization_status


UPLOAD_SCHEMA_VERSION = "shared-upload-intake-v0.1"
MAX_UPLOAD_BYTES = 4 * 1024 * 1024
READ_CHUNK_BYTES = 64 * 1024
SUPPORTED_UPLOAD_INTENTS = frozenset({"outline_import", "knowledge_import"})
SUPPORTED_MEDIA_TYPES = {
    "text/markdown": frozenset({".md", ".markdown"}),
    "text/plain": frozenset({".txt"}),
    "application/yaml": frozenset({".yaml", ".yml"}),
    "text/yaml": frozenset({".yaml", ".yml"}),
    "application/x-yaml": frozenset({".yaml", ".yml"}),
}
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_WINDOWS_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_ERROR_MESSAGES = {
    "UPLOAD_SCOPE_INVALID": "The target upload scope is invalid or unavailable.",
    "UPLOAD_INTENT_INVALID": "The upload intent is not supported.",
    "UPLOAD_FILENAME_INVALID": "The supplied filename is unsafe.",
    "UPLOAD_TYPE_UNSUPPORTED": "The file type is not supported.",
    "UPLOAD_TOO_LARGE": "The upload exceeds the configured size limit.",
    "UPLOAD_ENCODING_INVALID": "The upload must contain valid UTF-8 text.",
    "UPLOAD_RECEIVE_FAILED": "The upload could not be received safely.",
    "UPLOAD_INTEGRITY_FAILED": "The quarantined upload failed its integrity check.",
    "UPLOAD_NOT_FOUND": "The upload was not found.",
    "UPLOAD_SCOPE_MISMATCH": "The upload is bound to a different scope.",
    "UPLOAD_INTENT_MISMATCH": "The upload is bound to a different intent.",
    "COMMAND_ID_REUSE_CONFLICT": "The command_id was already used with a different upload request.",
}


class UploadIntakeError(RuntimeError):
    def __init__(self, code: str, *, developer_detail: str | None = None) -> None:
        super().__init__(_ERROR_MESSAGES.get(code, "Upload intake failed."))
        self.code = code
        self.developer_detail = developer_detail

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": str(self)}


@dataclass(frozen=True)
class UploadScope:
    kind: str
    story_id: str
    timeline_id: str

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass(frozen=True)
class ResolvedUpload:
    receipt: dict[str, Any]
    content: bytes

    def text(self) -> str:
        return self.content.decode("utf-8")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _stable_sha(value: Mapping[str, Any]) -> str:
    import json
    raw = json.dumps(dict(value), ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise UploadIntakeError("UPLOAD_RECEIVE_FAILED", developer_detail=str(exc)) from exc
    return dict(value) if isinstance(value, Mapping) else {}


def _atomic_yaml(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            stream.write(yaml.safe_dump(dict(value), allow_unicode=True, sort_keys=False))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


class UploadIntakeService:
    """Owns immutable byte receipt only; downstream services own meaning and publication."""

    def __init__(
        self,
        library_root: Path,
        *,
        max_upload_bytes: int = MAX_UPLOAD_BYTES,
        allow_shared: bool = False,
        fault_injector: Callable[[str], None] | None = None,
    ) -> None:
        self.library_root = library_root.resolve()
        self.max_upload_bytes = max_upload_bytes
        self.allow_shared = allow_shared
        self.fault_injector = fault_injector

    def create_upload(
        self,
        *,
        command_id: str,
        target_scope: Mapping[str, Any],
        upload_intent: str,
        original_filename: str,
        media_type: str,
        content: bytes | bytearray | BinaryIO,
    ) -> dict[str, Any]:
        command_id = self._validate_command_id(command_id)
        intent = str(upload_intent).strip()
        if intent not in SUPPORTED_UPLOAD_INTENTS:
            raise UploadIntakeError("UPLOAD_INTENT_INVALID")
        scope = self._resolve_scope(target_scope)
        safe_filename, media_type, suffix = self._validate_file_metadata(original_filename, media_type)
        scope_root = self._scope_root(scope)
        receiving_root = scope_root / ".receiving"
        stage = receiving_root / uuid.uuid4().hex
        stage.mkdir(parents=True, exist_ok=False)
        content_path = stage / f"content{suffix}"
        try:
            size_bytes, upload_sha256 = self._receive(content, content_path)
            request = {
                "target_scope": scope.as_dict(),
                "upload_intent": intent,
                "safe_filename": safe_filename,
                "media_type": media_type,
                "size_bytes": size_bytes,
                "upload_sha256": upload_sha256,
            }
            request_sha256 = _stable_sha(request)
            command_key = hashlib.sha256(command_id.encode("utf-8")).hexdigest()
            return self._with_command_lock(
                command_key,
                lambda: self._promote_or_reconcile(
                    command_id=command_id,
                    command_key=command_key,
                    scope=scope,
                    stage=stage,
                    original_filename=safe_filename,
                    request=request,
                    request_sha256=request_sha256,
                ),
            )
        except UploadIntakeError:
            raise
        except Exception as exc:
            raise UploadIntakeError("UPLOAD_RECEIVE_FAILED", developer_detail=str(exc)) from exc
        finally:
            if stage.exists():
                self._make_writable(content_path)
                shutil.rmtree(stage, ignore_errors=True)

    def validate_scope(self, value: Mapping[str, Any]) -> UploadScope:
        """Resolve logical scope through the existing Registry/Lifecycle authorities."""
        return self._resolve_scope(value)

    def resolve_upload(
        self,
        upload_id: str,
        *,
        expected_scope: Mapping[str, Any],
        expected_intent: str,
        expected_sha256: str | None = None,
    ) -> ResolvedUpload:
        if expected_intent not in SUPPORTED_UPLOAD_INTENTS:
            raise UploadIntakeError("UPLOAD_INTENT_INVALID")
        scope = self._resolve_scope(expected_scope)
        journal_path, journal = self._find_received_journal(upload_id)
        receipt = journal.get("receipt")
        if not isinstance(receipt, Mapping):
            raise UploadIntakeError("UPLOAD_NOT_FOUND")
        if dict(receipt.get("target_scope", {})) != scope.as_dict():
            raise UploadIntakeError("UPLOAD_SCOPE_MISMATCH")
        if receipt.get("upload_intent") != expected_intent:
            raise UploadIntakeError("UPLOAD_INTENT_MISMATCH")
        if expected_sha256 is not None and receipt.get("upload_sha256") != expected_sha256:
            raise UploadIntakeError("UPLOAD_INTEGRITY_FAILED")
        command_key = journal_path.stem
        suffix = Path(str(receipt.get("safe_filename", ""))).suffix.lower()
        content_path = self._scope_root(scope) / "objects" / command_key / f"content{suffix}"
        try:
            content = content_path.read_bytes()
        except OSError as exc:
            raise UploadIntakeError("UPLOAD_INTEGRITY_FAILED", developer_detail=str(exc)) from exc
        if len(content) != receipt.get("size_bytes") or hashlib.sha256(content).hexdigest() != receipt.get("upload_sha256"):
            raise UploadIntakeError("UPLOAD_INTEGRITY_FAILED")
        return ResolvedUpload(self._public_receipt(receipt), content)

    def _receive(self, content: bytes | bytearray | BinaryIO, target: Path) -> tuple[int, str]:
        source: BinaryIO = io.BytesIO(bytes(content)) if isinstance(content, (bytes, bytearray)) else content
        if not hasattr(source, "read"):
            raise UploadIntakeError("UPLOAD_RECEIVE_FAILED")
        digest = hashlib.sha256()
        decoder = codecs.getincrementaldecoder("utf-8")("strict")
        size = 0
        try:
            with target.open("xb") as stream:
                while True:
                    chunk = source.read(READ_CHUNK_BYTES)
                    if chunk in (b"", None):
                        break
                    if not isinstance(chunk, (bytes, bytearray)):
                        raise UploadIntakeError("UPLOAD_RECEIVE_FAILED")
                    raw = bytes(chunk)
                    size += len(raw)
                    if size > self.max_upload_bytes:
                        raise UploadIntakeError("UPLOAD_TOO_LARGE")
                    try:
                        decoder.decode(raw, final=False)
                    except UnicodeDecodeError as exc:
                        raise UploadIntakeError("UPLOAD_ENCODING_INVALID") from exc
                    digest.update(raw)
                    stream.write(raw)
                    self._inject("during_stream")
                try:
                    decoder.decode(b"", final=True)
                except UnicodeDecodeError as exc:
                    raise UploadIntakeError("UPLOAD_ENCODING_INVALID") from exc
                stream.flush()
                os.fsync(stream.fileno())
        except UploadIntakeError:
            raise
        except OSError as exc:
            raise UploadIntakeError("UPLOAD_RECEIVE_FAILED", developer_detail=str(exc)) from exc
        target.chmod(stat.S_IREAD)
        self._inject("after_content_write")
        return size, digest.hexdigest()

    def _promote_or_reconcile(
        self,
        *,
        command_id: str,
        command_key: str,
        scope: UploadScope,
        stage: Path,
        original_filename: str,
        request: Mapping[str, Any],
        request_sha256: str,
    ) -> dict[str, Any]:
        journal_path = self._command_root() / f"{command_key}.yaml"
        journal, prior_receipt = self._reserve_command(
            journal_path=journal_path,
            command_id=command_id,
            request_sha256=request_sha256,
            scope=scope,
        )
        if prior_receipt is not None:
            return self._public_receipt(prior_receipt)
        receipt = self._build_receipt(
            upload_id=str(journal["upload_id"]),
            command_id=command_id,
            scope=scope,
            original_filename=original_filename,
            request=request,
            request_sha256=request_sha256,
        )
        self._inject("before_receipt_write")
        _atomic_yaml(stage / "receipt.yaml", receipt)
        receipt = self._promote_stage(stage, scope, command_key, request_sha256)
        completed = {**journal, "storage_state": "RECEIVED", "receipt": dict(receipt), "completed_at": _now()}
        _atomic_yaml(journal_path, completed)
        return self._public_receipt(receipt)

    def _reserve_command(
        self,
        *,
        journal_path: Path,
        command_id: str,
        request_sha256: str,
        scope: UploadScope,
    ) -> tuple[dict[str, Any], Mapping[str, Any] | None]:
        journal = _read_yaml(journal_path)
        if journal:
            if journal.get("command_id") != command_id or journal.get("request_sha256") != request_sha256:
                raise UploadIntakeError("COMMAND_ID_REUSE_CONFLICT")
            receipt = journal.get("receipt")
            if journal.get("storage_state") == "RECEIVED" and isinstance(receipt, Mapping):
                return journal, receipt
            if not journal.get("upload_id"):
                raise UploadIntakeError("UPLOAD_RECEIVE_FAILED")
            return journal, None
        journal = {
            "schema_version": UPLOAD_SCHEMA_VERSION,
            "command_id": command_id,
            "request_sha256": request_sha256,
            "upload_id": f"up-{uuid.uuid4().hex}",
            "target_scope": scope.as_dict(),
            "storage_state": "RECEIVING",
            "reserved_at": _now(),
        }
        self._inject("before_command_reservation")
        _atomic_yaml(journal_path, journal)
        self._inject("after_command_reservation")
        return journal, None

    @staticmethod
    def _build_receipt(
        *,
        upload_id: str,
        command_id: str,
        scope: UploadScope,
        original_filename: str,
        request: Mapping[str, Any],
        request_sha256: str,
    ) -> dict[str, Any]:
        return {
            "schema_version": UPLOAD_SCHEMA_VERSION,
            "upload_id": upload_id,
            "command_id": command_id,
            "target_scope": scope.as_dict(),
            "upload_intent": request["upload_intent"],
            "safe_filename": request["safe_filename"],
            "original_filename_display": original_filename,
            "media_type": request["media_type"],
            "size_bytes": request["size_bytes"],
            "upload_sha256": request["upload_sha256"],
            "received_at": _now(),
            "storage_state": "RECEIVED",
            "request_sha256": request_sha256,
        }

    def _promote_stage(
        self,
        stage: Path,
        scope: UploadScope,
        command_key: str,
        request_sha256: str,
    ) -> dict[str, Any]:
        receipt = _read_yaml(stage / "receipt.yaml")
        target = self._scope_root(scope) / "objects" / command_key
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            existing = _read_yaml(target / "receipt.yaml")
            if existing.get("request_sha256") != request_sha256:
                raise UploadIntakeError("COMMAND_ID_REUSE_CONFLICT")
            receipt = existing
        else:
            self._inject("before_promotion")
            try:
                os.replace(stage, target)
            except OSError as exc:
                if not target.exists():
                    raise UploadIntakeError("UPLOAD_RECEIVE_FAILED", developer_detail=str(exc)) from exc
                existing = _read_yaml(target / "receipt.yaml")
                if existing.get("request_sha256") != request_sha256:
                    raise UploadIntakeError("COMMAND_ID_REUSE_CONFLICT")
                receipt = existing
        return receipt

    def _resolve_scope(self, value: Mapping[str, Any]) -> UploadScope:
        if not isinstance(value, Mapping):
            raise UploadIntakeError("UPLOAD_SCOPE_INVALID")
        kind = str(value.get("kind", ""))
        story_id = str(value.get("story_id", ""))
        timeline_id = str(value.get("timeline_id", ""))
        if kind == "shared":
            if not self.allow_shared or (story_id, timeline_id) != (SHARED_STORY_ID, SHARED_TIMELINE_ID):
                raise UploadIntakeError("UPLOAD_SCOPE_INVALID")
            return UploadScope(kind, story_id, timeline_id)
        if kind != "story" or not story_id or not timeline_id:
            raise UploadIntakeError("UPLOAD_SCOPE_INVALID")
        try:
            stories, timelines = registry_values(self.library_root)
        except Exception as exc:
            raise UploadIntakeError("UPLOAD_SCOPE_INVALID", developer_detail=str(exc)) from exc
        if story_id not in stories or (story_id, timeline_id) not in timelines:
            raise UploadIntakeError("UPLOAD_SCOPE_INVALID")
        initialization = project_initialization_status(self.library_root, story_id)
        if initialization is not None and not initialization.get("ready_to_open"):
            raise UploadIntakeError("UPLOAD_SCOPE_INVALID")
        return UploadScope(kind, story_id, timeline_id)

    @staticmethod
    def _validate_command_id(command_id: str) -> str:
        value = str(command_id).strip()
        if not value or len(value) > 128 or any(part in value for part in ("/", "\\", "..")) or _CONTROL.search(value):
            raise UploadIntakeError("COMMAND_ID_REUSE_CONFLICT")
        return value

    @staticmethod
    def _validate_file_metadata(filename: str, media_type: str) -> tuple[str, str, str]:
        safe = unicodedata.normalize("NFC", str(filename))
        normalized_media = str(media_type).split(";", 1)[0].strip().lower()
        if (
            not safe or len(safe) > 255 or safe in {".", ".."} or safe != safe.strip()
            or _CONTROL.search(safe) or any(char in safe for char in ("/", "\\", ":"))
            or Path(safe).name != safe or Path(safe).stem.casefold() in _WINDOWS_RESERVED
            or safe.endswith((".", " "))
        ):
            raise UploadIntakeError("UPLOAD_FILENAME_INVALID")
        suffix = Path(safe).suffix.lower()
        allowed = SUPPORTED_MEDIA_TYPES.get(normalized_media)
        if allowed is None or suffix not in allowed:
            raise UploadIntakeError("UPLOAD_TYPE_UNSUPPORTED")
        return safe, normalized_media, suffix

    def _with_command_lock(self, command_key: str, operation: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        lock_path = self._command_root() / f"{command_key}.lock"
        deadline = time.monotonic() + 5.0
        while True:
            try:
                with advisory_lock(lock_path):
                    return operation()
            except LockConflict:
                if time.monotonic() >= deadline:
                    raise UploadIntakeError("UPLOAD_RECEIVE_FAILED")
                time.sleep(0.01)

    def _find_received_journal(self, upload_id: str) -> tuple[Path, dict[str, Any]]:
        if not re.fullmatch(r"up-[a-f0-9]{32}", str(upload_id)):
            raise UploadIntakeError("UPLOAD_NOT_FOUND")
        for path in self._command_root().glob("*.yaml"):
            journal = _read_yaml(path)
            receipt = journal.get("receipt")
            if journal.get("storage_state") == "RECEIVED" and isinstance(receipt, Mapping) and receipt.get("upload_id") == upload_id:
                return path, journal
        raise UploadIntakeError("UPLOAD_NOT_FOUND")

    def _scope_root(self, scope: UploadScope) -> Path:
        if scope.kind == "shared":
            return shared_root(self.library_root) / "runtime" / "upload-intake"
        return story_runtime_root(self.library_root, scope.story_id) / "upload-intake"

    def _command_root(self) -> Path:
        return self.library_root / "runtime" / "upload-intake" / "commands"

    @staticmethod
    def _public_receipt(value: Mapping[str, Any]) -> dict[str, Any]:
        return {key: value.get(key) for key in (
            "schema_version", "upload_id", "command_id", "target_scope", "upload_intent",
            "safe_filename", "original_filename_display", "media_type", "size_bytes",
            "upload_sha256", "received_at", "storage_state",
        )}

    @staticmethod
    def _make_writable(path: Path) -> None:
        if path.exists():
            try:
                path.chmod(stat.S_IWRITE | stat.S_IREAD)
            except OSError:
                pass

    def _inject(self, point: str) -> None:
        if self.fault_injector:
            self.fault_injector(point)
