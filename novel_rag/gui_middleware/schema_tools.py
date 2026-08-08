from __future__ import annotations

import dataclasses
import types
from enum import Enum
from typing import Any, Mapping, Union, get_args, get_origin, get_type_hints


def annotation_schema(annotation: Any) -> dict[str, Any]:
    """Translate the transport-facing subset of Python typing into JSON Schema."""

    if annotation is Any:
        return {}
    if annotation is None or annotation is type(None):
        return {"type": "null"}
    if annotation is str:
        return {"type": "string"}
    if annotation is bool:
        return {"type": "boolean"}
    if annotation is int:
        return {"type": "integer"}
    if annotation is float:
        return {"type": "number"}
    if isinstance(annotation, type) and issubclass(annotation, Enum):
        values = [member.value for member in annotation]
        schema: dict[str, Any] = {"enum": values}
        if values and all(isinstance(value, str) for value in values):
            schema["type"] = "string"
        return schema
    if dataclasses.is_dataclass(annotation):
        return dataclass_json_schema(annotation, require_all=False, include_policy=False)

    origin = get_origin(annotation)
    args = get_args(annotation)
    if origin in (Union, types.UnionType):
        return {"anyOf": [annotation_schema(arg) for arg in args]}
    if origin in (list, tuple, set, frozenset):
        item = args[0] if args else Any
        return {"type": "array", "items": annotation_schema(item)}
    if origin in (dict, Mapping):
        value = args[1] if len(args) > 1 else Any
        return {"type": "object", "additionalProperties": annotation_schema(value)}
    return {}


def dataclass_json_schema(
    contract: type[Any],
    *,
    require_all: bool,
    include_policy: bool = True,
) -> dict[str, Any]:
    hints = get_type_hints(contract)
    properties: dict[str, Any] = {}
    required: list[str] = []
    for field in dataclasses.fields(contract):
        properties[field.name] = annotation_schema(hints.get(field.name, Any))
        if require_all or (field.default is dataclasses.MISSING and field.default_factory is dataclasses.MISSING):
            required.append(field.name)
    schema: dict[str, Any] = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": getattr(contract, "contract_name", contract.__name__),
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }
    if include_policy:
        schema.update({
            "x-unknown-field-policy": "ignore",
            "x-unknown-dangerous-action": "disabled",
        })
    return schema
