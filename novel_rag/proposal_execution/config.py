"""Single, server-owned Proposal provider configuration.

The GUI composition root reads this module once.  A missing or malformed
configuration is represented as an unavailable backend rather than preventing
the local server from starting.  Secrets never appear in repr/readiness data.
"""

from __future__ import annotations

import os
import re
import secrets
from dataclasses import dataclass, field
from math import isfinite
from types import MappingProxyType
from typing import TYPE_CHECKING, Mapping

if TYPE_CHECKING:
    from .knowledge_executor import KnowledgeProposalExecutor
    from .outline_executor import OutlineProposalExecutor

from .endpoint_policy import endpoint_allowed


DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEEPSEEK_MODEL = "deepseek-v4-flash"
# Reasoning models can take well over a minute to analyze long source
# documents; 60s used to abort requests before the final JSON was emitted.
DEFAULT_PROPOSAL_TIMEOUT_SECONDS = 240.0
PROPOSAL_BACKEND_UNAVAILABLE = "PROPOSAL_BACKEND_UNAVAILABLE"
PROPOSAL_PROVIDER_CONFIG_INVALID = "PROPOSAL_PROVIDER_CONFIG_INVALID"
_PROFILES = ("deep", "balanced", "fast")
_PROFILE_MODELS = MappingProxyType({profile: DEEPSEEK_MODEL for profile in _PROFILES})
_MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_MAX_TIMEOUT_SECONDS = 3600.0
_BASE_URL_PATTERN = re.compile(
    r"^https?://[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?(?::[0-9]{1,5})?(?:/[A-Za-z0-9._~-]+)*/?$"
)


@dataclass(frozen=True, repr=False)
class ProposalProviderConfig:
    """Validated-enough provider settings with safe diagnostics.

    Validation is deliberately non-throwing at the environment boundary: an
    invalid workstation setting must leave the GUI available while semantic
    analyze/retry capabilities remain disabled.
    """

    api_key: str | None = field(default=None, repr=False)
    base_url: str = DEEPSEEK_BASE_URL
    profile_models: Mapping[str, str] = field(default_factory=lambda: dict(_PROFILE_MODELS))
    timeout_seconds: float = DEFAULT_PROPOSAL_TIMEOUT_SECONDS
    # ``model`` is the small GUI-facing configuration seam.  The existing
    # profile mapping remains available for startup/test composition, but GUI
    # configuration deliberately binds one selected model to Proposal only.
    model: str | None = field(default=None, repr=False)
    _invalid_reason: str | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        key = self.api_key.strip() if isinstance(self.api_key, str) else ""
        requested_base_url = self.base_url.strip() if isinstance(self.base_url, str) else ""
        models = {
            str(profile): model.strip() if isinstance(model, str) else ""
            for profile, model in (self.profile_models.items() if isinstance(self.profile_models, Mapping) else ())
        }
        selected_model = self.model.strip() if isinstance(self.model, str) else ""
        if self.model is not None:
            models = {profile: selected_model for profile in _PROFILES}
        reason: str | None = None
        canonical_base_url = DEEPSEEK_BASE_URL
        if not key:
            reason = PROPOSAL_BACKEND_UNAVAILABLE
        else:
            if requested_base_url and not _BASE_URL_PATTERN.fullmatch(requested_base_url):
                reason = PROPOSAL_BACKEND_UNAVAILABLE
            elif requested_base_url and not endpoint_allowed(requested_base_url):
                reason = PROPOSAL_BACKEND_UNAVAILABLE
            elif requested_base_url:
                canonical_base_url = requested_base_url.rstrip("/")
            if set(models) != set(_PROFILES) or any(
                not _MODEL_ID.fullmatch(value) for value in models.values()
            ):
                reason = PROPOSAL_BACKEND_UNAVAILABLE
            if (
                isinstance(self.timeout_seconds, bool)
                or not isinstance(self.timeout_seconds, (int, float))
                or not isfinite(float(self.timeout_seconds))
                or self.timeout_seconds <= 0
                or self.timeout_seconds > _MAX_TIMEOUT_SECONDS
            ):
                reason = PROPOSAL_BACKEND_UNAVAILABLE
        object.__setattr__(self, "api_key", key)
        # Keep public diagnostics canonical even when an invalid override was
        # supplied; never echo arbitrary endpoint text.
        object.__setattr__(self, "base_url", canonical_base_url)
        object.__setattr__(self, "profile_models", MappingProxyType(models or dict(_PROFILE_MODELS)))
        object.__setattr__(self, "model", models.get("balanced", DEEPSEEK_MODEL))
        object.__setattr__(self, "_invalid_reason", reason)

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(provider='deepseek', configured={self.ready})"
        )

    @property
    def ready(self) -> bool:
        return self._invalid_reason is None

    @property
    def reason_code(self) -> str | None:
        return None if self.ready else PROPOSAL_BACKEND_UNAVAILABLE

    def readiness(self) -> dict[str, object]:
        """Return a GUI-safe status; never include the API key."""

        return {
            "provider": "deepseek",
            "base_url": self.base_url,
            "models": dict(self.profile_models),
            "model": self.model,
            "timeout_seconds": float(self.timeout_seconds)
            if isinstance(self.timeout_seconds, (int, float)) and not isinstance(self.timeout_seconds, bool)
            and isfinite(float(self.timeout_seconds))
            and 0 < self.timeout_seconds <= _MAX_TIMEOUT_SECONDS
            else None,
            "configured": self.ready,
            "api_key_configured": bool(self.api_key),
            "persistence": False,
            "reason_code": self.reason_code,
        }

    @classmethod
    def for_gui(
        cls,
        *,
        api_key: str | None,
        model: str,
        timeout_seconds: int | float,
        base_url: str | None = None,
    ) -> "ProposalProviderConfig":
        """Build the intentionally small, session-memory GUI configuration."""

        return cls(
            api_key=api_key,
            base_url=base_url if isinstance(base_url, str) else DEEPSEEK_BASE_URL,
            profile_models=_PROFILE_MODELS,
            timeout_seconds=timeout_seconds,
            model=model if isinstance(model, str) else "",
        )

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "ProposalProviderConfig":
        values = os.environ if env is None else env
        timeout_raw = values.get("DEEPSEEK_TIMEOUT_SECONDS", values.get("PROPOSAL_TIMEOUT_SECONDS"))
        timeout: object = DEFAULT_PROPOSAL_TIMEOUT_SECONDS
        if timeout_raw is not None:
            try:
                timeout = float(timeout_raw)
            except (TypeError, ValueError):
                timeout = timeout_raw
        # An invalid env override is reported as an unavailable backend
        # instead of silently being used; valid custom endpoints are honored.
        return cls(
            api_key=values.get("DEEPSEEK_API_KEY"),
            base_url=values.get("DEEPSEEK_BASE_URL", DEEPSEEK_BASE_URL),
            profile_models=_PROFILE_MODELS,
            timeout_seconds=timeout,  # type: ignore[arg-type]
            model=values.get("DEEPSEEK_MODEL", values.get("PROPOSAL_MODEL")),
        )


def build_proposal_executors(
    config: ProposalProviderConfig | None = None,
) -> tuple["OutlineProposalExecutor" | None, "KnowledgeProposalExecutor" | None, ProposalProviderConfig]:
    """Build the two formal domain executors, or two ``None`` values.

    This is intentionally a direct composition seam, not a provider registry
    or fallback mechanism.
    """

    selected = config or ProposalProviderConfig.from_env()
    if not selected.ready:
        return None, None, selected
    from .knowledge_executor import KnowledgeProposalExecutor
    from .model_client import DeepSeekProposalModelClient
    from .outline_executor import OutlineProposalExecutor

    client = DeepSeekProposalModelClient(
        selected.api_key,
        base_url=selected.base_url,
        profile_models=selected.profile_models,
    )
    if not client.ready:
        return None, None, selected
    return (
        OutlineProposalExecutor(
            client,
            timeout_seconds=selected.timeout_seconds,
            logical_model_profile="balanced",
        ),
        KnowledgeProposalExecutor(client, timeout_seconds=selected.timeout_seconds),
        selected,
    )


def test_proposal_provider(config: ProposalProviderConfig) -> dict[str, object]:
    """Exercise the selected Proposal model and return only safe diagnostics.

    This probe is deliberately transport-only: the returned assistant content
    is discarded and never crosses the GUI boundary.  It does not mutate the
    current application binding.
    """

    from .contracts import ProposalExecutionFailure
    from .model_client import DeepSeekProposalModelClient

    if not isinstance(config, ProposalProviderConfig) or not config.ready:
        return {
            "ok": False,
            "code": PROPOSAL_BACKEND_UNAVAILABLE,
            "message": "Proposal provider configuration is unavailable.",
            "diagnostics": None,
        }
    call_id = "provider-test-" + secrets.token_hex(8)
    client = DeepSeekProposalModelClient(
        config.api_key,
        base_url=config.base_url,
        profile_models=config.profile_models,
    )
    try:
        response = client.complete(
            prompt="Return one empty JSON object for a connectivity check.",
            response_schema={"type": "object", "additionalProperties": True},
            logical_profile="balanced",
            timeout_seconds=float(config.timeout_seconds),
            call_id=call_id,
        )
    except ProposalExecutionFailure as exc:
        return {
            "ok": False,
            "code": exc.code,
            "message": "Proposal provider connection test failed.",
            "diagnostics": exc.diagnostics.safe_dict() if exc.diagnostics is not None else None,
        }
    except Exception:
        # A provider/library exception must not cross the GUI boundary.
        return {
            "ok": False,
            "code": "PROVIDER_UNAVAILABLE",
            "message": "Proposal provider connection test failed.",
            "diagnostics": None,
        }
    return {
        "ok": True,
        "code": None,
        "message": "Proposal provider connection succeeded.",
        "diagnostics": response.diagnostics.safe_dict(),
    }


__all__ = [
    "DEFAULT_PROPOSAL_TIMEOUT_SECONDS",
    "DEEPSEEK_BASE_URL",
    "DEEPSEEK_MODEL",
    "PROPOSAL_BACKEND_UNAVAILABLE",
    "PROPOSAL_PROVIDER_CONFIG_INVALID",
    "ProposalProviderConfig",
    "build_proposal_executors",
    "test_proposal_provider",
]
