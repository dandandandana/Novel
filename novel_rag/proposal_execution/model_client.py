"""Single-provider, no-tool Proposal model client."""

from __future__ import annotations

import json
import socket
import time
from dataclasses import dataclass
from typing import Any, Callable, Mapping
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .contracts import ProposalExecutionFailure, ProviderProcessDiagnostics
from .endpoint_policy import endpoint_allowed


# DeepSeek v4 reasoning models spend tokens on chain-of-thought before the
# final JSON. Official docs cap output at 384K; live API accepts max_tokens
# in [1, 393216] (393216 = 384 * 1024), verified by real probe.
_PROFILE_MAX_TOKENS = {"deep": 393216, "balanced": 393216, "fast": 393216}
_DEEPSEEK_BASE_URL = "https://api.deepseek.com"


@dataclass(frozen=True, slots=True)
class RawModelResponse:
    content: str
    diagnostics: ProviderProcessDiagnostics


class DeepSeekProposalModelClient:
    """Call DeepSeek Chat Completions in JSON Object mode.

    JSON Object mode is transport assistance only. Domain parsers remain the
    validation boundary. The API key is intentionally absent from repr and
    diagnostics.
    """

    def __init__(
        self,
        api_key: str | None,
        *,
        base_url: str,
        profile_models: Mapping[str, str],
        opener: Callable[..., Any] = urlopen,
    ) -> None:
        self._api_key = api_key.strip() if isinstance(api_key, str) else ""
        self.base_url = base_url.rstrip("/")
        self.profile_models = {
            str(profile): str(model).strip()
            for profile, model in profile_models.items()
            if str(model).strip()
        }
        self._opener = opener

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(base_url={self.base_url!r}, "
            f"configured={self.ready})"
        )

    @property
    def ready(self) -> bool:
        return bool(
            self._api_key
            and endpoint_allowed(self.base_url)
            and all(self.profile_models.get(profile) for profile in _PROFILE_MAX_TOKENS)
        )

    def readiness(self) -> dict[str, Any]:
        return {
            "provider": "deepseek",
            "base_url": self.base_url,
            "models": dict(self.profile_models),
            "configured": self.ready,
            "reason_code": None if self.ready else "PROPOSAL_BACKEND_UNAVAILABLE",
        }

    def complete(
        self,
        *,
        prompt: str,
        response_schema: Mapping[str, Any],
        logical_profile: str,
        timeout_seconds: float,
        call_id: str,
        metadata: Mapping[str, str] | None = None,
        abort_requested: Callable[[], bool] | None = None,
    ) -> RawModelResponse:
        del metadata  # Explicitly accepted but never sent to the provider.
        if logical_profile not in _PROFILE_MAX_TOKENS:
            raise ProposalExecutionFailure(
                "MODEL_PROFILE_INVALID",
                "Proposal model profile is not configured.",
                call_id=call_id,
            )
        if not self.ready:
            raise ProposalExecutionFailure(
                "PROPOSAL_BACKEND_UNAVAILABLE",
                "Proposal model backend is unavailable.",
                call_id=call_id,
            )
        resolved_model = self.profile_models[logical_profile]
        if abort_requested is not None and abort_requested():
            raise ProposalExecutionFailure(
                "PROVIDER_ABORTED",
                "Proposal model request was cancelled.",
                retryable=True,
                call_id=call_id,
                provider_error_category="aborted",
            )
        if not isinstance(timeout_seconds, (int, float)) or isinstance(timeout_seconds, bool) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")

        schema_instruction = json.dumps(response_schema, ensure_ascii=False, separators=(",", ":"))
        body = {
            "model": resolved_model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Return one JSON object only. Follow this server-validated schema exactly; "
                        "unknown fields are forbidden: " + schema_instruction
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            "response_format": {"type": "json_object"},
            "max_tokens": _PROFILE_MAX_TOKENS[logical_profile],
            "stream": False,
        }
        request = Request(
            self.base_url + "/chat/completions",
            data=json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
            headers={
                "Authorization": "Bearer " + self._api_key,
                "Content-Type": "application/json",
            },
            method="POST",
        )
        started = time.monotonic()
        try:
            with self._opener(request, timeout=float(timeout_seconds)) as response:
                status = int(getattr(response, "status", 200))
                raw = response.read()
                request_id = response.headers.get("x-request-id") if getattr(response, "headers", None) else None
                if request_id is not None and not isinstance(request_id, str):
                    request_id = None
                if not 200 <= status < 300:
                    self._raise_http(status, logical_profile, resolved_model, call_id, started)
        except HTTPError as exc:
            self._raise_http(exc.code, logical_profile, resolved_model, call_id, started)
        except (TimeoutError, socket.timeout) as exc:
            diagnostics = self._diagnostics(logical_profile, resolved_model, call_id, started, category="timeout", timed_out=True)
            raise ProposalExecutionFailure(
                "PROVIDER_TIMEOUT",
                "Proposal model request timed out.",
                retryable=True,
                call_id=call_id,
                timed_out=True,
                provider_error_category="timeout",
                diagnostics=diagnostics,
            ) from None
        except URLError as exc:
            reason = exc.reason
            if isinstance(reason, (TimeoutError, socket.timeout)):
                diagnostics = self._diagnostics(logical_profile, resolved_model, call_id, started, category="timeout", timed_out=True)
                raise ProposalExecutionFailure(
                    "PROVIDER_TIMEOUT",
                    "Proposal model request timed out.",
                    retryable=True,
                    call_id=call_id,
                    timed_out=True,
                    provider_error_category="timeout",
                    diagnostics=diagnostics,
                ) from None
            diagnostics = self._diagnostics(logical_profile, resolved_model, call_id, started, category="network")
            raise ProposalExecutionFailure(
                "PROVIDER_UNAVAILABLE",
                "Proposal model backend is unavailable.",
                retryable=True,
                call_id=call_id,
                provider_error_category="network",
                diagnostics=diagnostics,
            ) from None

        try:
            envelope = json.loads(raw.decode("utf-8"))
            content = envelope["choices"][0]["message"]["content"]
            provider_request_id = envelope.get("id") or request_id
            if provider_request_id is not None and not isinstance(provider_request_id, str):
                raise TypeError("provider request id must be a string")
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError, IndexError, TypeError, AttributeError) as exc:
            diagnostics = self._diagnostics(logical_profile, resolved_model, call_id, started, status=status, request_id=request_id, category="malformed_envelope")
            raise ProposalExecutionFailure(
                "PROVIDER_MALFORMED_ENVELOPE",
                "Proposal model returned an invalid response envelope.",
                call_id=call_id,
                provider_error_category="malformed_envelope",
                diagnostics=diagnostics,
            ) from None
        if not isinstance(content, str) or not content.strip():
            diagnostics = self._diagnostics(logical_profile, resolved_model, call_id, started, status=status, request_id=provider_request_id, category="empty_response")
            raise ProposalExecutionFailure(
                "PROVIDER_EMPTY_RESPONSE",
                "Proposal model returned empty assistant content.",
                retryable=True,
                call_id=call_id,
                provider_error_category="empty_response",
                diagnostics=diagnostics,
            )
        return RawModelResponse(
            content=content,
            diagnostics=self._diagnostics(
                logical_profile,
                resolved_model,
                call_id,
                started,
                status=status,
                request_id=provider_request_id,
            ),
        )

    def _raise_http(self, status: int, profile: str, model: str, call_id: str, started: float) -> None:
        if status in {401, 403}:
            code, category, retryable = "PROVIDER_AUTH_FAILED", "authentication", False
        elif status == 429:
            code, category, retryable = "PROVIDER_RATE_LIMITED", "rate_limit", True
        elif status >= 500:
            code, category, retryable = "PROVIDER_UNAVAILABLE", "provider_5xx", True
        else:
            code, category, retryable = "PROVIDER_REQUEST_FAILED", "provider_4xx", False
        diagnostics = self._diagnostics(profile, model, call_id, started, status=status, category=category)
        raise ProposalExecutionFailure(
            code,
            "Proposal model request failed.",
            retryable=retryable,
            call_id=call_id,
            provider_error_category=category,
            diagnostics=diagnostics,
        ) from None

    def _diagnostics(
        self,
        profile: str,
        model: str,
        call_id: str,
        started: float,
        *,
        status: int | None = None,
        request_id: str | None = None,
        category: str | None = None,
        timed_out: bool = False,
    ) -> ProviderProcessDiagnostics:
        return ProviderProcessDiagnostics(
            provider="deepseek",
            logical_model_profile=profile,
            resolved_model=model,
            request_id=request_id,
            call_id=call_id,
            http_status=status,
            duration_ms=(time.monotonic() - started) * 1000,
            provider_error_category=category,
            timed_out=timed_out,
        )


class FakeProposalModelClient:
    """Deterministic lowest-seam fake; domain parsing still runs normally."""

    def __init__(self, content: str) -> None:
        self.content = content
        self.calls: list[dict[str, Any]] = []

    @property
    def ready(self) -> bool:
        return True

    def readiness(self) -> dict[str, Any]:
        return {"provider": "fake", "configured": True, "reason_code": None}

    def complete(self, **request: Any) -> RawModelResponse:
        self.calls.append(dict(request))
        return RawModelResponse(
            content=self.content,
            diagnostics=ProviderProcessDiagnostics(
                provider="fake",
                logical_model_profile=str(request["logical_profile"]),
                resolved_model="deterministic-fixture",
                call_id=str(request["call_id"]),
            ),
        )


__all__ = [
    "DeepSeekProposalModelClient",
    "FakeProposalModelClient",
    "RawModelResponse",
]
