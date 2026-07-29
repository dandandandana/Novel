from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from ..layout import knowledge_runtime_root
from .contracts import KNOWLEDGE_SCHEMA_VERSION, KnowledgeScope, sha256_bytes
from .errors import KnowledgeError


SUPPORTED_MEDIA_TYPES = {
    "text/markdown": ".md",
    "text/plain": ".txt",
    "application/yaml": ".yaml",
    "text/yaml": ".yaml",
}
MAX_UPLOAD_BYTES = 4 * 1024 * 1024
SAFE_FILENAME = re.compile(r"^[^/\\\x00-\x1f]+$")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dump(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(yaml.safe_dump(value, allow_unicode=True, sort_keys=False), encoding="utf-8")
    temporary.replace(path)


def import_root(library_root: Path, scope: KnowledgeScope, import_id: str) -> Path:
    if not import_id or any(part in import_id for part in ("/", "\\", "..")):
        raise KnowledgeError("KNOWLEDGE_IMPORT_INVALID", "import_id 包含非法路径片段")
    base = knowledge_runtime_root(
        library_root,
        story_id=scope.story_id if scope.kind == "story" else None,
        shared=scope.kind == "shared",
    )
    return base / import_id


def create_upload(
    library_root: Path,
    scope: KnowledgeScope,
    *,
    filename: str,
    media_type: str,
    content: bytes,
    import_id: str | None = None,
) -> tuple[Path, dict[str, Any]]:
    if not filename or not SAFE_FILENAME.fullmatch(filename) or Path(filename).name != filename:
        raise KnowledgeError("KNOWLEDGE_UPLOAD_UNSAFE_FILENAME", "文件名包含路径或不安全字符")
    suffix = Path(filename).suffix.lower()
    expected_suffix = SUPPORTED_MEDIA_TYPES.get(media_type)
    if expected_suffix is None or suffix not in ({expected_suffix} if expected_suffix != ".yaml" else {".yaml", ".yml"}):
        raise KnowledgeError("KNOWLEDGE_UPLOAD_UNSUPPORTED_FORMAT", "仅支持 Markdown、YAML 和 TXT")
    if len(content) > MAX_UPLOAD_BYTES:
        raise KnowledgeError("KNOWLEDGE_UPLOAD_TOO_LARGE", f"上传超过 {MAX_UPLOAD_BYTES} bytes")
    try:
        decoded = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise KnowledgeError("KNOWLEDGE_UPLOAD_INVALID_ENCODING", "上传必须是有效 UTF-8") from exc
    if suffix in {".yaml", ".yml"}:
        try:
            yaml.safe_load(decoded)
        except yaml.YAMLError as exc:
            raise KnowledgeError("KNOWLEDGE_UPLOAD_CORRUPT_DOCUMENT", "YAML 文件无法安全解析") from exc
    current_import_id = import_id or f"ki-{uuid.uuid4().hex}"
    root = import_root(library_root, scope, current_import_id)
    uploads = root / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    digest = sha256_bytes(content)
    existing = sorted(uploads.glob(f"*-{digest}{suffix}"))
    if existing:
        upload_id = existing[0].stem.split("-", 1)[0]
        duplicate = True
        target = existing[0]
    else:
        upload_id = f"up-{uuid.uuid4().hex}"
        target = uploads / f"{upload_id}-{digest}{suffix}"
        target.write_bytes(content)
        duplicate = False
    receipt = {
        "schema_version": KNOWLEDGE_SCHEMA_VERSION,
        "import_id": current_import_id,
        "upload_id": upload_id,
        "safe_filename": filename,
        "media_type": media_type,
        "size": len(content),
        "upload_sha256": digest,
        "received_at": utc_now(),
        "duplicate": duplicate,
    }
    _dump(root / "upload-receipt.yaml", receipt)
    return root, receipt
