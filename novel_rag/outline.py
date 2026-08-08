from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import uuid
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Iterable

import yaml

from .documents import RagDocument, load_document, read_yaml_mapping, registered_story_ids, registry_values, validate_document
from .index import SqliteIndex
from .layout import (
    OUTLINE_LEVELS,
    outline_deprecated_path,
    outline_document_path,
    story_index_path,
    story_outline_root,
    story_registry_root,
    story_runtime_root,
)
from .outline_validation import (
    validate_outline_storage_path as _validate_outline_storage_path,
    validate_outline_version_relations as _validate_outline_version_relations,
)


WORKSPACE_ROOT = Path(__file__).resolve().parents[1]


def _library_workspace_root(library_root: Path, workspace_root: Path | None = None) -> Path:
    """Resolve the authority for one library without widening containment.

    The repository root remains the default for standalone source parsing, but
    an application-owned temporary library is authoritative for its own
    library/index/runtime paths.  Callers can supply a wider, explicitly owned
    workspace when source files and the library intentionally live in one
    workspace.
    """

    return (workspace_root or library_root.resolve().parent).resolve()


ACTIVE_OUTLINE_STATUSES = ("active",)
LIST_FIELDS = (
    "goals",
    "must_happen",
    "must_preserve",
    "should_happen",
    "may_happen",
    "must_not_happen",
    "required_events",
    "required_order",
    "required_dialogue",
    "required_images",
    "required_reveals",
    "forbidden_reveals",
    "character_changes",
    "relationship_changes",
    "future_hooks",
)
SCALAR_FIELDS = ("summary", "opening_state", "required_result", "ending_state")
HARD_FIELDS = {
    "must_happen",
    "must_not_happen",
    "required_events",
    "required_order",
    "required_dialogue",
    "required_images",
    "required_reveals",
    "forbidden_reveals",
    "required_result",
}
TAG_FIELDS = {
    "必须发生": "must_happen",
    "建议发生": "should_happen",
    "可选": "may_happen",
    "禁止发生": "must_not_happen",
    "必须揭示": "required_reveals",
    "禁止揭示": "forbidden_reveals",
    "必须结果": "required_result",
    "结束状态": "ending_state",
}


class OutlineError(ValueError):
    pass


class OutlineConflictError(OutlineError):
    def __init__(self, message: str, conflicts: list[dict[str, Any]] | None = None):
        super().__init__(message)
        self.conflicts = conflicts or []


@dataclass(frozen=True)
class ParsedOutlineSource:
    source_path: Path
    data: dict[str, Any]
    raw_text: str
    source_span: str


@dataclass(frozen=True)
class OutlineImportAction:
    status: str
    target: Path
    document: dict[str, Any]
    existing: RagDocument | None = None
    archive_target: Path | None = None


@dataclass(frozen=True)
class OutlineImportPlan:
    story_id: str
    timeline_id: str
    actions: tuple[OutlineImportAction, ...]
    version_map: dict[str, Any]
    version_map_path: Path


@dataclass(frozen=True)
class OutlineStack:
    identity: dict[str, Any]
    sources: tuple[dict[str, Any], ...]
    documents: tuple[RagDocument, ...]
    missing_levels: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "outline_stack": {
                "identity": self.identity,
                "sources": list(self.sources),
                "missing_levels": list(self.missing_levels),
            }
        }


def ensure_within_workspace(path: Path, *, workspace_root: Path = WORKSPACE_ROOT) -> Path:
    root = workspace_root.resolve()
    target = path.resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise OutlineError(f"路径越出工作区 {root}: {target}") from exc
    return target


def _ensure_within(
    path: Path,
    parent: Path,
    label: str,
    *,
    workspace_root: Path | None = None,
) -> Path:
    authority = (workspace_root or parent.resolve()).resolve()
    target = ensure_within_workspace(path, workspace_root=authority)
    root = ensure_within_workspace(parent, workspace_root=authority)
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise OutlineError(f"{label} 越界: {target} 不在 {root} 内") from exc
    return target


def parse_outline_source(
    source: Path,
    *,
    workspace_root: Path | None = None,
) -> list[ParsedOutlineSource]:
    workspace_root = (workspace_root or WORKSPACE_ROOT).resolve()
    source = ensure_within_workspace(source, workspace_root=workspace_root)
    if not source.is_file():
        raise OutlineError(f"Outline 源文件不存在: {source}")
    suffix = source.suffix.lower()
    if suffix not in {".yaml", ".yml", ".md", ".txt"}:
        raise OutlineError(f"不支持的 Outline 输入格式: {source.suffix}")
    text = source.read_text(encoding="utf-8")
    if suffix in {".yaml", ".yml"}:
        try:
            values = list(yaml.safe_load_all(text))
        except yaml.YAMLError as exc:
            raise OutlineError(f"YAML 解析失败: {exc}") from exc
        if not values:
            raise OutlineError("YAML 中没有文档")
        parsed: list[ParsedOutlineSource] = []
        for index, value in enumerate(values, start=1):
            if not isinstance(value, dict):
                raise OutlineError(f"YAML document {index} 根节点必须是映射")
            canonical = yaml.safe_dump(value, allow_unicode=True, sort_keys=True)
            parsed.append(ParsedOutlineSource(source, value, canonical, f"yaml-document-{index}"))
        return parsed

    block_pattern = re.compile(
        r"(?ms)^:::outline\s*\n(?P<header>.*?)^:::\s*\n(?P<body>.*?)^:::end-outline\s*$"
    )
    matches = list(block_pattern.finditer(text))
    if matches:
        if text.count(":::outline") != len(matches) or text.count(":::end-outline") != len(matches):
            raise OutlineError("多层 Outline 块边界不完整")
        parsed = []
        for index, match in enumerate(matches, start=1):
            header = _parse_block_header(match.group("header"), index)
            body = match.group("body").strip()
            if not body:
                raise OutlineError(f"Outline 块 {index} 正文为空")
            parsed.append(
                ParsedOutlineSource(
                    source,
                    {"metadata": header, "_natural_text": body},
                    body,
                    f"lines-{text[:match.start()].count(chr(10)) + 1}-{text[:match.end()].count(chr(10)) + 1}",
                )
            )
        return parsed
    if ":::outline" in text or ":::end-outline" in text:
        raise OutlineError("多层 Outline 块边界不完整")
    if not text.strip():
        raise OutlineError("Outline 源文件为空")
    return [ParsedOutlineSource(source, {"_natural_text": text.strip()}, text.strip(), "full-file")]


def _parse_block_header(text: str, index: int) -> dict[str, Any]:
    header: dict[str, Any] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        if ":" not in line and "：" not in line:
            raise OutlineError(f"Outline 块 {index} 头部字段缺少冒号: {line}")
        key, value = re.split(r"[:：]", line, maxsplit=1)
        key, value = key.strip(), value.strip()
        if key == "level":
            key = "outline_level"
        elif key == "story":
            key = "story_id"
        elif key == "timeline":
            key = "timeline_id"
        if not key or not value:
            raise OutlineError(f"Outline 块 {index} 头部字段不完整: {line}")
        if key in {"volume", "chapter", "scene"}:
            try:
                header[key] = int(value)
            except ValueError as exc:
                raise OutlineError(f"Outline 块 {index} 的 {key} 必须是整数") from exc
        else:
            header[key] = value
    return header


def normalize_outline_document(
    parsed: ParsedOutlineSource,
    *,
    workspace_root: Path | None = None,
    story_id: str | None = None,
    timeline_id: str | None = None,
    level: str | None = None,
    volume: int | None = None,
    chapter: int | None = None,
    scene: int | None = None,
    title: str | None = None,
    outline_id: str | None = None,
    version: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    workspace_root = (workspace_root or WORKSPACE_ROOT).resolve()
    data = copy.deepcopy(parsed.data)
    raw_metadata = data.get("metadata", {})
    if raw_metadata is None:
        raw_metadata = {}
    if not isinstance(raw_metadata, dict):
        raise OutlineError("metadata 必须是映射")
    metadata = dict(raw_metadata)
    cli_values = {
        "story_id": story_id,
        "timeline_id": timeline_id,
        "outline_level": level,
        "volume": volume,
        "chapter": chapter,
        "scene": scene,
        "title": title,
        "outline_id": outline_id,
        "version": version,
        "status": status,
    }
    for key, value in cli_values.items():
        if value is None:
            continue
        existing = metadata.get(key)
        if existing not in (None, "") and _normalized_scalar(existing) != _normalized_scalar(value):
            raise OutlineError(f"CLI 参数与 metadata.{key} 冲突: {value!r} != {existing!r}")
        metadata[key] = value

    outline_level = str(metadata.get("outline_level", ""))
    if outline_level not in OUTLINE_LEVELS:
        raise OutlineError("必须通过 metadata 或 --level 明确声明 series/volume/chapter/scene")
    for key in ("volume", "chapter", "scene"):
        if metadata.get(key) not in (None, ""):
            try:
                metadata[key] = int(metadata[key])
            except (TypeError, ValueError) as exc:
                raise OutlineError(f"metadata.{key} 必须是整数") from exc

    natural_text = data.pop("_natural_text", None)
    if natural_text is not None:
        parsed_title, outline = _parse_natural_outline(str(natural_text), outline_level)
        if not metadata.get("title") and parsed_title:
            metadata["title"] = parsed_title
    else:
        outline = data.get("outline")
        if not isinstance(outline, dict):
            raise OutlineError("结构化 Outline 必须包含 outline 映射")
        outline = copy.deepcopy(outline)
        if "resolved_outline_contract" in data:
            raise OutlineError("resolved_outline_contract 是 runtime 产物，不能作为 outline 导入")

    metadata["document_type"] = metadata.get("document_type", "outline")
    if metadata["document_type"] != "outline":
        raise OutlineError("Outline 导入的 document_type 必须为 outline")
    metadata.setdefault("version", "1.0")
    metadata.setdefault("status", "active")
    if not metadata.get("outline_id"):
        metadata["outline_id"] = _default_outline_id(metadata)
    if not metadata.get("title"):
        metadata["title"] = _default_title(metadata)
    source_path = ensure_within_workspace(parsed.source_path, workspace_root=workspace_root)
    metadata["source_file"] = str(source_path.relative_to(workspace_root.resolve()).as_posix())
    metadata["source_span"] = parsed.source_span
    metadata.setdefault("created_at", date.today().isoformat())
    metadata["updated_at"] = metadata.get("updated_at") or date.today().isoformat()
    metadata.setdefault("supersedes", None)
    document_key = build_document_key(metadata)
    metadata["document_key"] = document_key
    metadata.setdefault("document_id", build_document_id(metadata))
    normalized_outline = _normalize_outline(outline, document_key)
    hash_material = {
        "story_id": metadata.get("story_id"),
        "timeline_id": metadata.get("timeline_id"),
        "outline_level": metadata.get("outline_level"),
        "outline_id": metadata.get("outline_id"),
        "arc": metadata.get("arc"),
        "title": metadata.get("title"),
        "status": metadata.get("status"),
        "volume": metadata.get("volume"),
        "chapter": metadata.get("chapter"),
        "scene": metadata.get("scene"),
        "outline": normalized_outline,
    }
    metadata["source_hash"] = hashlib.sha256(
        json.dumps(hash_material, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    document = {"metadata": metadata, "outline": normalized_outline}
    errors = validate_document(RagDocument(parsed.source_path, metadata, {"outline": normalized_outline}))
    if errors:
        raise OutlineError("; ".join(errors))
    return document


def _normalized_scalar(value: Any) -> Any:
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return value


def _default_outline_id(metadata: dict[str, Any]) -> str:
    level = metadata.get("outline_level")
    if level == "series":
        return "main"
    if level == "volume":
        return f"volume-{int(metadata.get('volume', 0)):02d}"
    if level == "chapter":
        return f"volume-{int(metadata.get('volume', 0)):02d}-chapter-{int(metadata.get('chapter', 0)):03d}"
    return (
        f"volume-{int(metadata.get('volume', 0)):02d}-chapter-{int(metadata.get('chapter', 0)):03d}"
        f"-scene-{int(metadata.get('scene', 0)):03d}"
    )


def _default_title(metadata: dict[str, Any]) -> str:
    level = metadata.get("outline_level")
    if level == "series":
        return "全书总纲"
    if level == "volume":
        return f"第{metadata.get('volume')}卷卷纲"
    if level == "chapter":
        return f"第{metadata.get('volume')}卷第{metadata.get('chapter')}章细纲"
    return f"第{metadata.get('volume')}卷第{metadata.get('chapter')}章场景{metadata.get('scene')}细纲"


def build_document_key(metadata: dict[str, Any]) -> str:
    return "|".join(
        str(metadata.get(key, "") if metadata.get(key) is not None else "")
        for key in (
            "story_id", "timeline_id", "outline_level", "volume", "chapter", "scene", "outline_id"
        )
    )


def build_document_id(metadata: dict[str, Any]) -> str:
    digest = hashlib.sha256(build_document_key(metadata).encode("utf-8")).hexdigest()[:12]
    return f"outline-{metadata.get('outline_level')}-{digest}-v{metadata.get('version', '1.0')}"


def _normalize_outline(outline: dict[str, Any], document_key: str) -> dict[str, Any]:
    normalized: dict[str, Any] = {}
    for key in SCALAR_FIELDS:
        normalized[key] = copy.deepcopy(outline.get(key, ""))
    for field_name in LIST_FIELDS:
        values = outline.get(field_name, [])
        if values in (None, ""):
            values = []
        if not isinstance(values, list):
            raise OutlineError(f"outline.{field_name} 必须是列表")
        normalized[field_name] = [
            _normalize_constraint(item, document_key, field_name, index + 1)
            for index, item in enumerate(values)
        ]
    nodes = outline.get("nodes", [])
    if not isinstance(nodes, list):
        raise OutlineError("outline.nodes 必须是列表")
    normalized["nodes"] = [
        _normalize_node(node, document_key, index + 1) for index, node in enumerate(nodes)
    ]
    overrides = outline.get("overrides", [])
    if not isinstance(overrides, list):
        raise OutlineError("outline.overrides 必须是列表")
    normalized["overrides"] = [_normalize_override(value, index + 1) for index, value in enumerate(overrides)]
    if "scene_context" in outline:
        if not isinstance(outline["scene_context"], dict):
            raise OutlineError("outline.scene_context 必须是映射")
        normalized["scene_context"] = copy.deepcopy(outline["scene_context"])
    return normalized


def _normalize_constraint(item: Any, document_key: str, field_name: str, order: int) -> dict[str, Any]:
    if isinstance(item, dict):
        value = copy.deepcopy(item)
        content = value.get("content")
        if content in (None, ""):
            raise OutlineError(f"outline.{field_name}[{order - 1}] 缺少 content")
    else:
        content = item
        value = {"content": item}
    if not isinstance(content, (str, int, float)):
        raise OutlineError(f"outline.{field_name}[{order - 1}].content 必须是标量")
    value["content"] = str(content).strip()
    if not value["content"]:
        raise OutlineError(f"outline.{field_name}[{order - 1}].content 不能为空")
    value.setdefault("constraint_id", _stable_id(document_key, field_name, value["content"], order, "constraint"))
    value.setdefault("order", order)
    return value


def _normalize_node(node: Any, document_key: str, order: int) -> dict[str, Any]:
    if isinstance(node, dict):
        value = copy.deepcopy(node)
        content = value.get("content", "")
    else:
        value = {"content": node}
        content = node
    if content in (None, ""):
        raise OutlineError(f"outline.nodes[{order - 1}] 缺少 content")
    value["content"] = str(content).strip()
    value.setdefault("order", order)
    value.setdefault("title", "")
    value.setdefault("constraint_kind", "ordinary")
    value.setdefault("required_result", "")
    value.setdefault("tags", [])
    value.setdefault("source_span", None)
    value.setdefault("node_id", _stable_id(document_key, "nodes", value["content"], int(value["order"]), "node"))
    return value


def _normalize_override(value: Any, order: int) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise OutlineError(f"outline.overrides[{order - 1}] 必须是映射")
    result = copy.deepcopy(value)
    target = result.get("target")
    if not isinstance(target, dict) or not target.get("document_key") or not target.get("constraint_id"):
        raise OutlineError(f"outline.overrides[{order - 1}].target 必须包含 document_key/constraint_id")
    if result.get("operation") not in {"replace", "remove", "narrow"}:
        raise OutlineError(f"outline.overrides[{order - 1}].operation 无效")
    if not result.get("reason"):
        raise OutlineError(f"outline.overrides[{order - 1}].reason 必填")
    if result.get("override_strength", "normal") not in {"normal", "hard"}:
        raise OutlineError(f"outline.overrides[{order - 1}].override_strength 无效")
    result.setdefault("override_id", f"override-{order:03d}")
    result.setdefault("override_strength", "normal")
    return result


def _stable_id(document_key: str, field_name: str, content: str, order: int, prefix: str) -> str:
    payload = f"{document_key}|{field_name}|{_normalize_text(content)}|{order}"
    return f"{prefix}-{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:16]}"


def _normalize_text(value: str) -> str:
    return " ".join(value.replace("\r\n", "\n").replace("\r", "\n").split())


def _parse_natural_outline(text: str, level: str) -> tuple[str | None, dict[str, Any]]:
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").split("\n")]
    tagged: dict[str, list[str]] = {field: [] for field in TAG_FIELDS.values() if field not in SCALAR_FIELDS}
    tagged_scalars: dict[str, str] = {}
    remaining: list[str] = []
    tag_pattern = re.compile(r"^\s*\[(?P<tag>[^\]]+)\]\s*(?P<content>.+?)\s*$")
    for line in lines:
        match = tag_pattern.match(line)
        if match and match.group("tag") in TAG_FIELDS:
            field_name = TAG_FIELDS[match.group("tag")]
            content = match.group("content").strip()
            if field_name in SCALAR_FIELDS:
                if field_name in tagged_scalars:
                    raise OutlineError(f"自然语言 Outline 中重复声明 [{match.group('tag')}]")
                tagged_scalars[field_name] = content
            else:
                tagged.setdefault(field_name, []).append(content)
        else:
            remaining.append(line)
    if level == "series":
        title, outline = _parse_series_text(remaining)
    elif level in {"volume", "chapter"}:
        title, outline = _parse_numbered_text(remaining)
    else:
        title, outline = _parse_scene_text(remaining)
    for field_name, values in tagged.items():
        if values:
            outline.setdefault(field_name, []).extend(values)
    outline.update(tagged_scalars)
    outline.setdefault("raw_text", text)
    return title, outline


def _parse_series_text(lines: list[str]) -> tuple[str | None, dict[str, Any]]:
    summary_lines: list[str] = []
    nodes: list[dict[str, Any]] = []
    current_title: str | None = None
    current_lines: list[str] = []

    def flush() -> None:
        nonlocal current_title, current_lines
        content = "\n".join(line for line in current_lines if line.strip()).strip()
        if current_title is not None:
            nodes.append({"order": len(nodes) + 1, "title": current_title, "content": content or current_title})
        elif content:
            summary_lines.append(content)
        current_title, current_lines = None, []

    heading = re.compile(r"^\s*([^\d\s][^：:]{0,80})[：:]\s*$")
    for line in lines:
        match = heading.match(line)
        if match:
            flush()
            current_title = match.group(1).strip()
        else:
            current_lines.append(line)
    flush()
    return None, {"summary": "\n".join(summary_lines).strip(), "nodes": nodes}


def _parse_numbered_text(lines: list[str]) -> tuple[str | None, dict[str, Any]]:
    title: str | None = None
    nodes: list[dict[str, Any]] = []
    preamble: list[str] = []
    number_pattern = re.compile(r"^\s*(\d+)\s*[.．、]\s*(.+?)\s*$")
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        match = number_pattern.match(line)
        if match:
            nodes.append({"order": int(match.group(1)), "title": "", "content": match.group(2).strip()})
            continue
        if nodes:
            nodes[-1]["content"] += "\n" + stripped
            continue
        heading = re.match(r"^(.+?)[：:]\s*$", stripped)
        if title is None and heading:
            title = heading.group(1).strip()
        else:
            preamble.append(stripped)
    seen_orders: set[int] = set()
    for node in nodes:
        if node["order"] in seen_orders:
            raise OutlineError(f"编号节点顺序重复: {node['order']}")
        seen_orders.add(node["order"])
    return title, {"summary": "\n".join(preamble), "nodes": nodes}


def _parse_scene_text(lines: list[str]) -> tuple[str | None, dict[str, Any]]:
    field_map = {
        "POV": "pov", "视角": "pov", "时间": "time", "地点": "location",
        "参与者": "participants", "进入状态": "entry_state", "退出条件": "exit_condition",
    }
    title: str | None = None
    context: dict[str, Any] = {}
    body_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        match = re.match(r"^([^：:]+)[：:]\s*(.*)$", stripped)
        if match and match.group(1).strip() in field_map:
            key = field_map[match.group(1).strip()]
            value: Any = match.group(2).strip()
            if key == "participants":
                value = [part.strip() for part in re.split(r"[、,，]", value) if part.strip()]
            context[key] = value
        elif title is None and match and re.match(r"^(场景|Scene)", match.group(1).strip(), re.IGNORECASE):
            title = match.group(1).strip()
            if match.group(2).strip():
                body_lines.append(match.group(2).strip())
        else:
            body_lines.append(line)
    numbered_title, outline = _parse_numbered_text(body_lines)
    if context:
        outline["scene_context"] = context
    return title or numbered_title, outline


def validate_outline_documents(
    library_root: Path,
    documents: Iterable[dict[str, Any]],
    *,
    workspace_root: Path | None = None,
) -> list[str]:
    authority = _library_workspace_root(library_root, workspace_root)
    library_root = _ensure_within(library_root, authority, "知识库", workspace_root=authority)
    stories, timelines = registry_values(library_root)
    errors: list[str] = []
    seen: set[str] = set()
    values = list(documents)
    for index, value in enumerate(values):
        metadata = value.get("metadata", {}) if isinstance(value, dict) else {}
        document = RagDocument(Path(str(metadata.get("source_file", f"input-{index}"))), metadata, {"outline": value.get("outline")})
        for error in validate_document(document):
            errors.append(f"document[{index}]: {error}")
        story_id = str(metadata.get("story_id", ""))
        timeline_id = str(metadata.get("timeline_id", ""))
        if story_id not in stories:
            errors.append(f"document[{index}]: 未注册 story_id: {story_id}")
        if (story_id, timeline_id) not in timelines:
            errors.append(f"document[{index}]: 未注册 timeline_id: {story_id}/{timeline_id}")
        key = str(metadata.get("document_key", ""))
        if key in seen:
            errors.append(f"document[{index}]: 同批次 document_key 重复: {key}")
        seen.add(key)
        try:
            target = outline_document_path(
                library_root, story_id, str(metadata.get("outline_level")),
                timeline_id=str(metadata.get("timeline_id", "main")),
                volume=metadata.get("volume"), chapter=metadata.get("chapter"),
                scene=metadata.get("scene"), outline_id=str(metadata.get("outline_id", "main")),
            )
            _ensure_within(target, story_outline_root(library_root, story_id), "Outline 目标")
        except (ValueError, OutlineError) as exc:
            errors.append(f"document[{index}]: {exc}")
    incoming_keys = {
        str(value.get("metadata", {}).get("document_key", ""))
        for value in values if isinstance(value, dict)
    }
    available: dict[tuple[str, str], list[str]] = {}

    def register_constraints(value: dict[str, Any]) -> None:
        metadata = value.get("metadata", {})
        outline = value.get("outline", {})
        if not isinstance(metadata, dict) or not isinstance(outline, dict):
            return
        document_key = str(metadata.get("document_key", ""))
        for field_name in LIST_FIELDS:
            for item in outline.get(field_name, []) if isinstance(outline.get(field_name, []), list) else []:
                if isinstance(item, dict) and item.get("constraint_id"):
                    available.setdefault((document_key, str(item["constraint_id"])), []).append(field_name)

    for value in values:
        register_constraints(value)
    for story_id in {str(value.get("metadata", {}).get("story_id", "")) for value in values}:
        if story_id not in stories:
            continue
        for path in story_outline_root(library_root, story_id).rglob("*.yaml"):
            try:
                stored = load_document(path)
            except Exception:
                continue
            if stored.metadata.get("status") != "active":
                continue
            if str(stored.metadata.get("document_key", "")) in incoming_keys:
                continue
            register_constraints({"metadata": stored.metadata, **stored.body})
    for index, value in enumerate(values):
        outline = value.get("outline", {}) if isinstance(value, dict) else {}
        for override in outline.get("overrides", []) if isinstance(outline, dict) else []:
            target = override.get("target", {}) if isinstance(override, dict) else {}
            target_key = (str(target.get("document_key", "")), str(target.get("constraint_id", "")))
            matches = available.get(target_key, [])
            if len(matches) != 1:
                errors.append(f"document[{index}]: override target 必须唯一命中，实际 {len(matches)}: {target_key}")
            elif matches[0] in HARD_FIELDS and override.get("override_strength", "normal") != "hard":
                errors.append(f"document[{index}]: 硬约束 {matches[0]} 只能由 hard override 修改")
    return errors


def validate_outline_document(
    library_root: Path,
    document: dict[str, Any],
    *,
    workspace_root: Path | None = None,
) -> list[str]:
    """Validate one normalized Outline document without writing files or indexes."""
    return validate_outline_documents(library_root, [document], workspace_root=workspace_root)


def validate_outline_storage_path(library_root: Path, path: Path, metadata: dict[str, Any]) -> list[str]:
    return _validate_outline_storage_path(library_root, path, metadata)


def validate_outline_version_relations(documents: Iterable[RagDocument]) -> list[tuple[Path, str]]:
    return _validate_outline_version_relations(documents)


def plan_outline_import(
    library_root: Path,
    documents: list[dict[str, Any]],
    *,
    replace: bool = False,
    new_version: str | None = None,
    workspace_root: Path | None = None,
) -> OutlineImportPlan:
    authority = _library_workspace_root(library_root, workspace_root)
    errors = validate_outline_documents(library_root, documents, workspace_root=authority)
    if errors:
        raise OutlineError("\n".join(errors))
    identities = {(d["metadata"]["story_id"], d["metadata"]["timeline_id"]) for d in documents}
    if len(identities) != 1:
        raise OutlineError("一次导入事务只能属于同一 story_id/timeline_id")
    story_id, timeline_id = next(iter(identities))
    version_map_path = story_registry_root(library_root, story_id) / "version-map.yaml"
    version_map = read_yaml_mapping(version_map_path)
    rows = version_map.setdefault("versions", [])
    if not isinstance(rows, list):
        raise OutlineError("story version-map.yaml 的 versions 必须是列表")
    actions: list[OutlineImportAction] = []
    for value in documents:
        metadata = value["metadata"]
        target = outline_document_path(
            library_root, story_id, metadata["outline_level"], volume=metadata.get("volume"),
            timeline_id=str(metadata.get("timeline_id", "main")),
            chapter=metadata.get("chapter"), scene=metadata.get("scene"),
            outline_id=metadata.get("outline_id", "main"),
        )
        _ensure_within(target, story_outline_root(library_root, story_id), "Outline 目标")
        existing = load_document(target) if target.exists() else None
        action_document = copy.deepcopy(value)
        status = "created"
        archive_target: Path | None = None
        if existing is not None:
            if existing.metadata.get("document_key") != metadata.get("document_key"):
                raise OutlineConflictError(f"目标坐标已被其他 document_key 占用: {target}")
            if existing.metadata.get("source_hash") == metadata.get("source_hash"):
                status = "unchanged"
                action_document = {"metadata": existing.metadata, **existing.body}
            else:
                if not replace and new_version is None:
                    raise OutlineConflictError(f"同 key 内容已变化，必须显式使用 --replace 或 --new-version: {target}")
                status = "replace"
                next_version = new_version or _increment_version(str(existing.metadata.get("version", "1.0")))
                action_document["metadata"]["version"] = next_version
                action_document["metadata"]["supersedes"] = existing.document_id
                action_document["metadata"]["document_id"] = build_document_id(action_document["metadata"])
                action_document["metadata"]["updated_at"] = date.today().isoformat()
                archive_target = outline_deprecated_path(target, str(existing.metadata.get("version", "1.0")))
                _ensure_within(archive_target, story_outline_root(library_root, story_id), "Outline 归档")
                if archive_target.exists():
                    raise OutlineConflictError(f"Outline 归档目标已存在: {archive_target}")
        family = f"outline:{metadata['document_key']}"
        row = next((item for item in rows if isinstance(item, dict) and item.get("document_family") == family), None)
        if status != "unchanged":
            superseded = [existing.document_id] if existing is not None else []
            new_row = {
                "document_family": family,
                "current": action_document["metadata"]["document_id"],
                "supersedes": superseded,
                "reason": "Outline MVP 导入或显式版本更新",
            }
            if row is None:
                rows.append(new_row)
            else:
                previous = list(row.get("supersedes", []))
                row.clear()
                row.update(new_row)
                row["supersedes"] = list(dict.fromkeys([*superseded, *previous]))
        actions.append(OutlineImportAction(status, target, action_document, existing, archive_target))
    return OutlineImportPlan(story_id, timeline_id, tuple(actions), version_map, version_map_path)


def _increment_version(value: str) -> str:
    match = re.fullmatch(r"(\d+)(?:\.(\d+))?", value)
    if not match:
        raise OutlineError(f"无法自动递增版本号: {value!r}")
    major = int(match.group(1))
    minor = int(match.group(2) or 0) + 1
    return f"{major}.{minor}"


def import_outline_documents(
    library_root: Path,
    index_root: Path,
    documents: list[dict[str, Any]],
    *,
    dry_run: bool = False,
    replace: bool = False,
    new_version: str | None = None,
    workspace_root: Path | None = None,
) -> dict[str, Any]:
    authority = _library_workspace_root(library_root, workspace_root)
    library_root = _ensure_within(library_root, authority, "知识库", workspace_root=authority)
    index_root = _ensure_within(index_root, authority, "索引", workspace_root=authority)
    plan = plan_outline_import(
        library_root,
        documents,
        replace=replace,
        new_version=new_version,
        workspace_root=authority,
    )
    report = {
        "dry_run": dry_run,
        "source_files": sorted({d["metadata"]["source_file"] for d in documents}),
        "parsed_documents": len(documents),
        "target_files": [str(action.target) for action in plan.actions],
        "create": [str(action.target) for action in plan.actions if action.status == "created"],
        "unchanged": [str(action.target) for action in plan.actions if action.status == "unchanged"],
        "replace": [str(action.target) for action in plan.actions if action.status == "replace"],
        "index_actions": [] if all(a.status == "unchanged" for a in plan.actions) else [plan.story_id],
        "warnings": [],
        "conflicts": [],
    }
    if dry_run or all(action.status == "unchanged" for action in plan.actions):
        return {"outline_import": report}
    _commit_import_plan(library_root, index_root, plan)
    return {"outline_import": report}


def _dump_yaml(value: dict[str, Any]) -> bytes:
    return yaml.safe_dump(value, allow_unicode=True, sort_keys=False, width=120).encode("utf-8")


def _commit_import_plan(library_root: Path, index_root: Path, plan: OutlineImportPlan) -> None:
    token = uuid.uuid4().hex
    changed = [action for action in plan.actions if action.status != "unchanged"]
    temp_files: dict[Path, Path] = {}
    moved_archives: list[tuple[Path, Path]] = []
    archived_original_bytes: dict[Path, bytes] = {}
    installed_targets: list[Path] = []
    version_backup: Path | None = None
    database_backup: Path | None = None
    database_path = story_index_path(index_root, plan.story_id)
    temp_database = database_path.with_name(f".{database_path.name}.{token}.tmp")
    created_directories: list[Path] = []
    committed = False
    try:
        for action in changed:
            _mkdir_tracked(action.target.parent, created_directories)
            temp = action.target.with_name(f".{action.target.name}.{token}.tmp")
            temp.write_bytes(_dump_yaml(action.document))
            temp_files[action.target] = temp
        _mkdir_tracked(plan.version_map_path.parent, created_directories)
        version_temp = plan.version_map_path.with_name(f".{plan.version_map_path.name}.{token}.tmp")
        version_temp.write_bytes(_dump_yaml(plan.version_map))
        temp_files[plan.version_map_path] = version_temp

        for action in changed:
            if action.existing is not None and action.archive_target is not None:
                _mkdir_tracked(action.archive_target.parent, created_directories)
                archived_original_bytes[action.archive_target] = action.target.read_bytes()
                os.replace(action.target, action.archive_target)
                archived = load_document(action.archive_target)
                archived_value = {"metadata": dict(archived.metadata), **archived.body}
                archived_value["metadata"]["status"] = "deprecated"
                archived_value["metadata"]["updated_at"] = date.today().isoformat()
                action.archive_target.write_bytes(_dump_yaml(archived_value))
                moved_archives.append((action.archive_target, action.target))
            os.replace(temp_files[action.target], action.target)
            installed_targets.append(action.target)

        if plan.version_map_path.exists():
            version_backup = plan.version_map_path.with_name(f".{plan.version_map_path.name}.{token}.bak")
            os.replace(plan.version_map_path, version_backup)
        os.replace(temp_files[plan.version_map_path], plan.version_map_path)

        from .service import load_valid_documents

        loaded, issues = load_valid_documents(library_root, story_id=plan.story_id, include_shared=True)
        if issues:
            raise OutlineError("导入后校验失败:\n" + "\n".join(f"{i.path}: {i.message}" for i in issues))
        story_documents = [d for d in loaded if d.metadata.get("story_id") == plan.story_id]
        _mkdir_tracked(database_path.parent, created_directories)
        SqliteIndex(temp_database).rebuild(story_documents)
        if database_path.exists():
            database_backup = database_path.with_name(f".{database_path.name}.{token}.bak")
            os.replace(database_path, database_backup)
        os.replace(temp_database, database_path)

        for action in changed:
            rows = SqliteIndex(database_path).filter_documents(
                plan.story_id, plan.timeline_id, document_type="outline", statuses=["active"],
                metadata_filters={"document_key": action.document["metadata"]["document_key"]},
            )
            if [row.document_id for row in rows] != [action.document["metadata"]["document_id"]]:
                raise OutlineError(f"导入后精确检索验证失败: {action.target}")
        committed = True
    except Exception:
        if database_path.exists() and database_backup is not None:
            database_path.unlink()
        if database_backup is not None and database_backup.exists():
            os.replace(database_backup, database_path)
        if plan.version_map_path.exists():
            plan.version_map_path.unlink()
        if version_backup is not None and version_backup.exists():
            os.replace(version_backup, plan.version_map_path)
        for target in reversed(installed_targets):
            if target.exists():
                target.unlink()
        for archive, target in reversed(moved_archives):
            if archive.exists():
                archive.write_bytes(archived_original_bytes[archive])
                os.replace(archive, target)
        raise
    finally:
        for path in [*temp_files.values(), temp_database, version_backup, database_backup]:
            if path is not None and path.exists():
                path.unlink()
        if not committed:
            for directory in reversed(created_directories):
                if directory.exists() and not any(directory.iterdir()):
                    directory.rmdir()


def _mkdir_tracked(path: Path, created: list[Path]) -> None:
    missing: list[Path] = []
    current = path
    while not current.exists():
        missing.append(current)
        current = current.parent
    for directory in reversed(missing):
        directory.mkdir()
        created.append(directory)


def get_formal_outline_documents(
    library_root: Path,
    index_root: Path,
    *,
    story_id: str,
    timeline_id: str,
    workspace_root: Path | None = None,
) -> tuple[RagDocument, ...]:
    """Return every active formal Outline document for one logical timeline.

    The exact index and document metadata are authoritative. Callers never need to
    derive hierarchy or identity from storage paths and this query performs no writes.
    """

    authority = _library_workspace_root(library_root, workspace_root)
    library_root = _ensure_within(library_root, authority, "知识库", workspace_root=authority)
    index_root = _ensure_within(index_root, authority, "索引", workspace_root=authority)
    stories, timelines = registry_values(library_root)
    if story_id not in stories:
        raise OutlineError(f"未注册 story_id: {story_id}")
    if (story_id, timeline_id) not in timelines:
        raise OutlineError(f"未注册 timeline_id: {story_id}/{timeline_id}")
    database = story_index_path(index_root, story_id)
    if not database.is_file():
        return ()

    rows = SqliteIndex(database).filter_documents(
        story_id,
        timeline_id,
        document_type="outline",
        statuses=list(ACTIVE_OUTLINE_STATUSES),
    )
    documents: list[RagDocument] = []
    coordinates: dict[tuple[Any, ...], str] = {}
    for row in rows:
        path = _ensure_within(Path(row.source_file), story_outline_root(library_root, story_id), "Outline 来源")
        document = load_document(path)
        metadata = document.metadata
        if metadata.get("story_id") != story_id or metadata.get("timeline_id") != timeline_id:
            raise OutlineConflictError("Outline 索引与正式文档 scope 不一致")
        level = str(metadata.get("outline_level", ""))
        coordinate = (
            level,
            metadata.get("outline_id") if level == "series" else None,
            metadata.get("volume"),
            metadata.get("chapter"),
            metadata.get("scene"),
        )
        if coordinate in coordinates:
            raise OutlineConflictError(
                f"同一层级坐标存在多个 active Outline: {level}",
                [_conflict("duplicate_active", f"{level} 坐标存在多个 active 文档", coordinates[coordinate], document.document_id)],
            )
        coordinates[coordinate] = document.document_id
        documents.append(document)

    level_order = {"series": 0, "volume": 1, "chapter": 2, "scene": 3}
    documents.sort(key=lambda item: (
        level_order.get(str(item.metadata.get("outline_level")), 99),
        int(item.metadata.get("volume") or -1),
        int(item.metadata.get("chapter") or -1),
        int(item.metadata.get("scene") or -1),
        str(item.metadata.get("outline_id") or ""),
    ))
    return tuple(documents)


def formal_document_sha256(document: RagDocument) -> str:
    """Return the same canonical full-document digest used by Formal Outline views."""

    value = {
        "metadata": copy.deepcopy(dict(document.metadata)),
        **copy.deepcopy(dict(document.body)),
    }
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def get_outline_stack(
    library_root: Path,
    index_root: Path,
    *,
    story_id: str,
    timeline_id: str,
    volume: int | None = None,
    chapter: int | None = None,
    scene: int | None = None,
    workspace_root: Path | None = None,
) -> OutlineStack:
    authority = _library_workspace_root(library_root, workspace_root)
    library_root = _ensure_within(library_root, authority, "知识库", workspace_root=authority)
    index_root = _ensure_within(index_root, authority, "索引", workspace_root=authority)
    stories, timelines = registry_values(library_root)
    if story_id not in stories:
        raise OutlineError(f"未注册 story_id: {story_id}")
    if (story_id, timeline_id) not in timelines:
        raise OutlineError(f"未注册 timeline_id: {story_id}/{timeline_id}")
    if scene is not None and (volume is None or chapter is None):
        raise OutlineError("请求 scene Stack 时必须提供 volume/chapter")
    if chapter is not None and volume is None:
        raise OutlineError("请求 chapter Stack 时必须提供 volume")
    database = story_index_path(index_root, story_id)
    if not database.exists():
        raise OutlineError(f"小说索引不存在，请先导入或执行 index: {database}")
    index = SqliteIndex(database)
    requested = ["series"]
    if volume is not None:
        requested.append("volume")
    if chapter is not None:
        requested.append("chapter")
    if scene is not None:
        requested.append("scene")
    documents: list[RagDocument] = []
    sources: list[dict[str, Any]] = []
    missing: list[str] = []
    for level in requested:
        filters: dict[str, Any] = {"outline_level": level}
        if level in {"volume", "chapter", "scene"}:
            filters["volume"] = volume
        if level in {"chapter", "scene"}:
            filters["chapter"] = chapter
        if level == "scene":
            filters["scene"] = scene
        rows = index.filter_documents(
            story_id, timeline_id, document_type="outline", statuses=list(ACTIVE_OUTLINE_STATUSES),
            metadata_filters=filters,
        )
        if len(rows) > 1:
            raise OutlineConflictError(
                f"同一层级坐标存在多个 active Outline: {level}",
                [_conflict("duplicate_active", f"{level} 命中 {len(rows)} 个 active 文档", rows[0].source_file, rows[1].source_file)],
            )
        if not rows:
            missing.append(level)
            continue
        row = rows[0]
        path = _ensure_within(Path(row.source_file), story_outline_root(library_root, story_id), "Outline 来源")
        document = load_document(path)
        documents.append(document)
        sources.append({
            "outline_level": level,
            "document_key": document.metadata.get("document_key"),
            "document_id": document.document_id,
            "path": str(path),
            "source_file": document.metadata.get("source_file"),
            "version": document.metadata.get("version"),
            "document_sha256": formal_document_sha256(document),
        })
    identity = {
        "story_id": story_id, "timeline_id": timeline_id,
        "volume": volume, "chapter": chapter, "scene": scene,
    }
    return OutlineStack(identity, tuple(sources), tuple(documents), tuple(missing))


def resolve_outline_contract(stack: OutlineStack) -> dict[str, Any]:
    constraints: dict[str, list[dict[str, Any]]] = {field: [] for field in LIST_FIELDS}
    scalar_values: dict[str, dict[str, Any]] = {field: {} for field in SCALAR_FIELDS}
    outline_nodes: list[dict[str, Any]] = []
    constraint_lookup: dict[tuple[str, str], dict[str, Any]] = {}
    override_log: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []

    for document in stack.documents:
        metadata = document.metadata
        level = str(metadata["outline_level"])
        outline = document.body.get("outline", {})
        trace_base = {
            "document_key": metadata["document_key"],
            "outline_level": level,
            "path": str(document.path.resolve()),
            "source_file": metadata.get("source_file"),
            "version": metadata["version"],
        }
        for field_name in SCALAR_FIELDS:
            value = outline.get(field_name)
            if value not in (None, "", [], {}):
                if level in scalar_values[field_name] and scalar_values[field_name][level]["content"] != value:
                    conflicts.append(_conflict(
                        "scalar_scope_conflict", f"{field_name} 在 {level} 作用域互斥",
                        scalar_values[field_name][level]["source_trace"][0], trace_base,
                    ))
                scalar_values[field_name][level] = {
                    "content": value,
                    "source_trace": [{**trace_base, "field": field_name, "node_id": None, "source_span": metadata.get("source_span"), "relation": "introduced"}],
                }
        for field_name in LIST_FIELDS:
            values = outline.get(field_name, [])
            if not isinstance(values, list):
                continue
            for value in values:
                item = copy.deepcopy(value)
                constraint_id = str(item["constraint_id"])
                content = str(item["content"])
                normalized = _normalize_text(content).casefold()
                resolved = {
                    "constraint_id": constraint_id,
                    "kind": field_name,
                    "content": content,
                    "scope": level,
                    "strength": "hard" if field_name in HARD_FIELDS else ("optional" if field_name == "may_happen" else "normal"),
                    "source_trace": [{
                        **trace_base, "field": field_name, "node_id": constraint_id,
                        "source_span": item.get("source_span") or metadata.get("source_span"), "relation": "introduced",
                    }],
                    "_normalized": normalized,
                    "_active": True,
                }
                duplicate = next((existing for existing in constraints[field_name] if existing["_normalized"] == normalized and existing["_active"]), None)
                if duplicate:
                    duplicate["source_trace"].append({
                        **trace_base, "field": field_name, "node_id": constraint_id,
                        "source_span": item.get("source_span") or metadata.get("source_span"), "relation": "inherited",
                    })
                    constraint_lookup[(metadata["document_key"], constraint_id)] = duplicate
                else:
                    constraints[field_name].append(resolved)
                    constraint_lookup[(metadata["document_key"], constraint_id)] = resolved

        for node in outline.get("nodes", []):
            if not isinstance(node, dict):
                continue
            node_id = str(node.get("node_id", ""))
            if not node_id:
                continue
            outline_nodes.append({
                "node_id": node_id,
                "order": node.get("order"),
                "title": node.get("title", ""),
                "content": node.get("content", ""),
                "constraint_kind": node.get("constraint_kind", "ordinary"),
                "required_result": node.get("required_result", ""),
                "tags": copy.deepcopy(node.get("tags", [])),
                "scope": level,
                "source_trace": [{
                    **trace_base,
                    "field": "nodes",
                    "node_id": node_id,
                    "source_span": node.get("source_span") or metadata.get("source_span"),
                    "relation": "introduced",
                }],
            })

        for override in outline.get("overrides", []):
            target = override["target"]
            target_key = (str(target["document_key"]), str(target["constraint_id"]))
            resolved_target = constraint_lookup.get(target_key)
            if resolved_target is None or not resolved_target["_active"]:
                conflicts.append(_conflict("override_target_missing", f"override target 不存在或不唯一: {target_key}", trace_base, target))
                continue
            if resolved_target["strength"] == "hard" and override.get("override_strength", "normal") != "hard":
                conflicts.append(_conflict("hard_override_required", "硬约束只能由 hard override 修改", resolved_target["source_trace"], trace_base))
                continue
            operation = override["operation"]
            old_trace = copy.deepcopy(resolved_target["source_trace"])
            for trace in old_trace:
                trace["relation"] = "overridden"
            for trace in resolved_target["source_trace"]:
                trace["relation"] = "overridden"
            if operation in {"remove", "replace"}:
                resolved_target["_active"] = False
            replacement_item: dict[str, Any] | None = None
            if operation in {"replace", "narrow"}:
                replacement = override.get("replacement")
                if isinstance(replacement, dict):
                    replacement_content = replacement.get("content")
                else:
                    replacement_content = replacement
                if replacement_content in (None, ""):
                    conflicts.append(_conflict("override_replacement_missing", f"{operation} override 缺少 replacement", trace_base, override))
                    continue
                replacement_id = f"{override['override_id']}-replacement"
                replacement_item = {
                    "constraint_id": replacement_id,
                    "kind": resolved_target["kind"],
                    "content": str(replacement_content),
                    "scope": level,
                    "strength": resolved_target["strength"],
                    "source_trace": [*old_trace, {
                        **trace_base, "field": "overrides", "node_id": override["override_id"],
                        "source_span": metadata.get("source_span"), "relation": "refined" if operation == "narrow" else "overridden",
                    }],
                    "_normalized": _normalize_text(str(replacement_content)).casefold(),
                    "_active": True,
                }
                constraints[resolved_target["kind"]].append(replacement_item)
                constraint_lookup[(metadata["document_key"], replacement_id)] = replacement_item
            override_log.append({
                "override_id": override["override_id"], "operation": operation,
                "target": target, "reason": override["reason"],
                "override_strength": override.get("override_strength", "normal"),
                "replacement_constraint_id": replacement_item["constraint_id"] if replacement_item else None,
                "source": trace_base,
            })

    must = {item["_normalized"]: item for item in constraints["must_happen"] if item["_active"]}
    must_not = {item["_normalized"]: item for item in constraints["must_not_happen"] if item["_active"]}
    for key in sorted(set(must) & set(must_not)):
        conflicts.append(_conflict(
            "must_vs_must_not", f"同一事件同时要求发生与禁止发生: {must[key]['content']}",
            must[key]["source_trace"], must_not[key]["source_trace"],
        ))
    if conflicts:
        raise OutlineConflictError("resolved_outline_contract 存在 hard conflict", conflicts)

    def public_items(field_name: str) -> list[dict[str, Any]]:
        return [
            {key: value for key, value in item.items() if not key.startswith("_")}
            for item in constraints[field_name] if item["_active"]
        ]

    contract = {
        "identity": stack.identity,
        "stack": list(stack.sources),
        "source_trace": [
            {
                "document_key": source.get("document_key"),
                "outline_level": source.get("outline_level"),
                "path": source.get("path"),
                "source_file": source.get("source_file"),
                "version": source.get("version"),
            }
            for source in stack.sources
        ],
        "inherited_goals": public_items("goals"),
        "must_happen": public_items("must_happen"),
        "must_preserve": public_items("must_preserve"),
        "should_happen": public_items("should_happen"),
        "may_happen": public_items("may_happen"),
        "must_not_happen": public_items("must_not_happen"),
        "required_events": public_items("required_events"),
        "required_order": public_items("required_order"),
        "required_dialogue": public_items("required_dialogue"),
        "required_images": public_items("required_images"),
        "required_reveals": public_items("required_reveals"),
        "forbidden_reveals": public_items("forbidden_reveals"),
        "character_changes": public_items("character_changes"),
        "relationship_changes": public_items("relationship_changes"),
        "required_result": scalar_values["required_result"],
        "opening_state": scalar_values["opening_state"],
        "ending_state": scalar_values["ending_state"],
        "summary": scalar_values["summary"],
        "outline_nodes": outline_nodes,
        "future_hooks": public_items("future_hooks"),
        "unresolved_nonblocking": [{"missing_outline_level": level} for level in stack.missing_levels],
        "conflicts": [],
        "override_log": override_log,
    }
    return {"resolved_outline_contract": contract}


def _conflict(kind: str, message: str, left: Any, right: Any) -> dict[str, Any]:
    payload = json.dumps([kind, message, left, right], ensure_ascii=False, sort_keys=True, default=str)
    return {
        "conflict_id": f"conflict-{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:12]}",
        "severity": "hard",
        "type": kind,
        "message": message,
        "left_source": left,
        "right_source": right,
        "suggested_action": "修正来源 Outline，或添加满足强度要求的显式 override",
    }


def write_resolved_contract(
    library_root: Path,
    story_id: str,
    output: Path,
    contract: dict[str, Any],
    *,
    workspace_root: Path | None = None,
) -> Path:
    authority = _library_workspace_root(library_root, workspace_root)
    library_root = _ensure_within(library_root, authority, "知识库", workspace_root=authority)
    runtime = story_runtime_root(library_root, story_id)
    target = output if output.is_absolute() else runtime / output
    target = _ensure_within(target, runtime, "runtime 输出", workspace_root=authority)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    temp.write_bytes(_dump_yaml(contract))
    os.replace(temp, target)
    return target


def normalize_sources(
    sources: Iterable[Path],
    *,
    workspace_root: Path | None = None,
    **defaults: Any,
) -> list[dict[str, Any]]:
    source_paths = [Path(source) for source in sources]
    workspace_root = (workspace_root or WORKSPACE_ROOT).resolve()
    documents: list[dict[str, Any]] = []
    for source in source_paths:
        for parsed in parse_outline_source(source, workspace_root=workspace_root):
            documents.append(
                normalize_outline_document(parsed, workspace_root=workspace_root, **defaults)
            )
    return documents
