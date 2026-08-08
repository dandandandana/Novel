"""Neutral, cross-domain contracts for Proposal semantic execution.

These classes are deliberately independent of GUI transport, of the
Outline/Knowledge domain modules, and of the provider client itself.  They
carry only immutable input identity, technical diagnostics, the provider
failure exception, and the size validation used by every semantic caller.
No module in this package may import from ``knowledge``, ``outline``,
``proposal_execution``, or any middleware layer.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from types import MappingProxyType
from typing import Any, Mapping, Protocol


# Upload intake is bounded at four MiB.  Proposal execution uses the same
# deterministic UTF-8-byte metric and may be narrowed by a caller when the
# selected model profile has a smaller budget.
MAX_PROPOSAL_SOURCE_BYTES = 4 * 1024 * 1024
DEFAULT_MAX_PROPOSAL_SOURCE_BYTES = MAX_PROPOSAL_SOURCE_BYTES


def _freeze(value: Any) -> Any:
    """Return a recursively immutable representation of simple JSON values."""

    if isinstance(value, Mapping):
        return MappingProxyType({str(key): _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, tuple):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, set):
        return frozenset(_freeze(item) for item in value)
    return value


@dataclass(frozen=True, slots=True)
class ProposalSource:
    """Immutable source receipt plus decoded semantic text.

    ``text`` is intentionally excluded from the generated repr.  Callers
    that need diagnostics should use :meth:`safe_dict`, never ``asdict`` on
    this object.
    """

    upload_id: str
    safe_filename: str
    original_filename_display: str
    media_type: str
    size_bytes: int
    upload_sha256: str
    target_scope: Mapping[str, Any]
    upload_intent: str
    text: str = field(repr=False)

    def __post_init__(self) -> None:
        for name in (
            "upload_id",
            "safe_filename",
            "original_filename_display",
            "media_type",
            "upload_sha256",
            "upload_intent",
            "text",
        ):
            if not isinstance(getattr(self, name), str):
                raise TypeError(f"{name} must be str")
        if isinstance(self.size_bytes, bool) or not isinstance(self.size_bytes, int):
            raise TypeError("size_bytes must be int")
        if self.size_bytes < 0:
            raise ValueError("size_bytes must be non-negative")
        if not isinstance(self.target_scope, Mapping):
            raise TypeError("target_scope must be a mapping")
        object.__setattr__(self, "target_scope", _freeze(self.target_scope))

    def safe_dict(self) -> dict[str, Any]:
        """Return receipt metadata without source text."""

        return {
            "upload_id": self.upload_id,
            "safe_filename": self.safe_filename,
            "original_filename_display": self.original_filename_display,
            "media_type": self.media_type,
            "size_bytes": self.size_bytes,
            "upload_sha256": self.upload_sha256,
            "target_scope": _thaw(self.target_scope),
            "upload_intent": self.upload_intent,
        }


def _thaw(value: Any) -> Any:
    """Copy a frozen metadata value into ordinary JSON-compatible containers."""

    if isinstance(value, Mapping):
        return {key: _thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw(item) for item in value]
    if isinstance(value, frozenset):
        return sorted(_thaw(item) for item in value)
    return value


@dataclass(frozen=True, slots=True)
class ProposalExecutionContext:
    """Identity and routing context for one semantic execution attempt."""

    import_id: str
    command_id: str
    call_id: str
    scope_kind: str
    story_id: str | None
    timeline_id: str | None
    intent: str
    logical_model_profile: str

    def __post_init__(self) -> None:
        for name in (
            "import_id",
            "command_id",
            "call_id",
            "scope_kind",
            "intent",
            "logical_model_profile",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        for name in ("story_id", "timeline_id"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{name} must be a non-empty string or None")


@dataclass(frozen=True, slots=True)
class ProposalExecutorProtocol(Protocol):
    """Small injection seam owned by the lifecycle service."""

    def execute(self, request: Any) -> Mapping[str, Any]: ...


@dataclass(frozen=True, slots=True)
class ProviderProcessDiagnostics:
    """Safe technical metadata for a single provider attempt.

    This contract intentionally has no raw prompt, source, response, headers,
    token, or secret fields.
    """

    provider: str
    logical_model_profile: str
    resolved_model: str | None = None
    request_id: str | None = None
    call_id: str | None = None
    http_status: int | None = None
    duration_ms: float | None = None
    provider_error_category: str | None = None
    timed_out: bool = False
    aborted: bool = False
    diagnostics_id: str | None = None

    def __post_init__(self) -> None:
        for name in ("provider", "logical_model_profile"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        for name in (
            "resolved_model",
            "request_id",
            "call_id",
            "provider_error_category",
            "diagnostics_id",
        ):
            value = getattr(self, name)
            if value is not None and not isinstance(value, str):
                raise TypeError(f"{name} must be str or None")
        if self.http_status is not None and (
            isinstance(self.http_status, bool) or not isinstance(self.http_status, int)
        ):
            raise TypeError("http_status must be int or None")
        if self.duration_ms is not None and (
            isinstance(self.duration_ms, bool)
            or not isinstance(self.duration_ms, (int, float))
            or not isfinite(float(self.duration_ms))
            or self.duration_ms < 0
        ):
            raise ValueError("duration_ms must be a finite non-negative number")
        if not isinstance(self.timed_out, bool) or not isinstance(self.aborted, bool):
            raise TypeError("timed_out and aborted must be bool")

    def safe_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "logical_model_profile": self.logical_model_profile,
            "resolved_model": self.resolved_model,
            "request_id": self.request_id,
            "call_id": self.call_id,
            "http_status": self.http_status,
            "duration_ms": self.duration_ms,
            "provider_error_category": self.provider_error_category,
            "timed_out": self.timed_out,
            "aborted": self.aborted,
            "diagnostics_id": self.diagnostics_id,
        }


class ProposalExecutionFailure(Exception):
    """The only failure protocol crossing a Proposal execution boundary."""

    def __init__(
        self,
        code: str,
        safe_message: str,
        *,
        retryable: bool = False,
        call_id: str | None = None,
        diagnostics_id: str | None = None,
        provider_error_category: str | None = None,
        timed_out: bool = False,
        diagnostics: ProviderProcessDiagnostics | None = None,
    ) -> None:
        if not isinstance(code, str) or not code.strip():
            raise ValueError("code must be a non-empty string")
        if not isinstance(safe_message, str) or not safe_message.strip():
            raise ValueError("safe_message must be a non-empty string")
        if not isinstance(retryable, bool) or not isinstance(timed_out, bool):
            raise TypeError("retryable and timed_out must be bool")
        if call_id is not None and not isinstance(call_id, str):
            raise TypeError("call_id must be str or None")
        if diagnostics_id is None and diagnostics is not None:
            diagnostics_id = diagnostics.diagnostics_id
        if diagnostics_id is not None and not isinstance(diagnostics_id, str):
            raise TypeError("diagnostics_id must be str or None")
        if provider_error_category is not None and not isinstance(provider_error_category, str):
            raise TypeError("provider_error_category must be str or None")
        if diagnostics is not None and not isinstance(diagnostics, ProviderProcessDiagnostics):
            raise TypeError("diagnostics must be ProviderProcessDiagnostics or None")
        self.code = code
        self.safe_message = safe_message
        self.retryable = retryable
        self.call_id = call_id
        self.diagnostics_id = diagnostics_id
        self.provider_error_category = provider_error_category
        self.timed_out = timed_out
        self.diagnostics = diagnostics
        # Exception.__str__ is deliberately the safe message only.
        super().__init__(safe_message)

    @property
    def timeout(self) -> bool:
        """Compatibility alias for callers that use a timeout status name."""

        return self.timed_out

    def safe_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "safe_message": self.safe_message,
            "retryable": self.retryable,
            "call_id": self.call_id,
            "diagnostics_id": self.diagnostics_id,
            "provider_error_category": self.provider_error_category,
            "timed_out": self.timed_out,
        }


def validate_source_size(
    source_or_text: ProposalSource | str | bytes,
    *,
    max_bytes: int = MAX_PROPOSAL_SOURCE_BYTES,
    call_id: str | None = None,
) -> int:
    """Validate UTF-8 byte size without truncating or chunking.

    Returns the measured byte count.  Oversize input raises the shared
    ``ProposalExecutionFailure`` with the stable ``SOURCE_TOO_LARGE`` code.
    """

    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 0:
        raise ValueError("max_bytes must be a non-negative integer")
    if isinstance(source_or_text, ProposalSource):
        raw = source_or_text.text.encode("utf-8")
    elif isinstance(source_or_text, str):
        raw = source_or_text.encode("utf-8")
    elif isinstance(source_or_text, bytes):
        raw = source_or_text
    else:
        raise TypeError("source_or_text must be ProposalSource, str, or bytes")
    measured = len(raw)
    if measured > max_bytes:
        raise ProposalExecutionFailure(
            "SOURCE_TOO_LARGE",
            "Proposal source exceeds the configured semantic input limit.",
            retryable=False,
            call_id=call_id,
        )
    return measured


validate_proposal_source_size = validate_source_size
validate_input_size = validate_source_size


__all__ = [
    "DEFAULT_MAX_PROPOSAL_SOURCE_BYTES",
    "MAX_PROPOSAL_SOURCE_BYTES",
    "ProposalExecutionContext",
    "ProposalExecutorProtocol",
    "ProposalExecutionFailure",
    "ProposalSource",
    "ProviderProcessDiagnostics",
    "validate_input_size",
    "validate_proposal_source_size",
    "validate_source_size",
]
