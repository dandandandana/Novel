from __future__ import annotations

import io
import json
import socket
from urllib.error import HTTPError, URLError

import pytest

from novel_rag.proposal_execution.contracts import ProposalExecutionFailure
from novel_rag.proposal_execution.endpoint_policy import endpoint_allowed
from novel_rag.proposal_execution.model_client import (
    DeepSeekProposalModelClient,
    FakeProposalModelClient,
)


CONFIG = {
    "base_url": "https://api.deepseek.com",
    "profile_models": {profile: "deepseek-v4-flash" for profile in ("deep", "balanced", "fast")},
}


def client(api_key="secret", **kwargs):
    return DeepSeekProposalModelClient(api_key, **CONFIG, **kwargs)


class Response:
    status = 200
    headers = {"x-request-id": "request-1"}

    def __init__(self, value: object) -> None:
        self.raw = json.dumps(value).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self) -> bytes:
        return self.raw


def invoke(client: DeepSeekProposalModelClient):
    return client.complete(
        prompt="synthetic source",
        response_schema={"type": "object", "required": ["documents"]},
        logical_profile="balanced",
        timeout_seconds=2,
        call_id="call-1",
    )


def test_balanced_profile_keeps_reasoning_headroom() -> None:
    # deepseek-v4-flash is a reasoning model: it spends tokens on chain-of-thought
    # before emitting the final JSON. Long analysis sources used to exhaust the
    # budget and return empty/truncated content, so balanced must keep headroom.
    captured = {}

    def opener(request, **_kwargs):
        captured["request"] = request
        return Response({"id": "provider-1", "choices": [{"message": {"content": "{}"}}]})

    model_client = client(opener=opener)
    model_client.complete(
        prompt="synthetic source",
        response_schema={},
        logical_profile="balanced",
        timeout_seconds=2,
        call_id="call-1",
    )
    body = json.loads(captured["request"].data)
    assert body["max_tokens"] >= 16384

def test_request_is_deepseek_json_object_without_tools() -> None:
    captured = {}

    def opener(request, **kwargs):
        captured["request"] = request
        captured.update(kwargs)
        return Response({"id": "provider-1", "choices": [{"message": {"content": '{"documents":[]}'}}]})

    model_client = client("secret-value", opener=opener)
    result = invoke(model_client)
    body = json.loads(captured["request"].data)
    assert body["model"] == "deepseek-v4-flash"
    assert body["response_format"] == {"type": "json_object"}
    assert "tools" not in body
    assert "required" in body["messages"][0]["content"]
    assert captured["timeout"] == 2.0
    assert result.content == '{"documents":[]}'
    assert result.diagnostics.request_id == "provider-1"
    assert "secret-value" not in repr(model_client)
    assert "synthetic source" not in str(result.diagnostics.safe_dict())


@pytest.mark.parametrize("profile", ["deep", "balanced", "fast"])
def test_logical_profiles_resolve_to_frozen_model(profile: str) -> None:
    def opener(_request, **_kwargs):
        return Response({"choices": [{"message": {"content": "{}"}}]})

    result = client(opener=opener).complete(
        prompt="x",
        response_schema={},
        logical_profile=profile,
        timeout_seconds=1,
        call_id="call",
    )
    assert result.diagnostics.resolved_model == "deepseek-v4-flash"


def test_none_profile_and_unconfigured_client_fail_closed() -> None:
    with pytest.raises(ProposalExecutionFailure, match="profile") as invalid:
        client().complete(
            prompt="x", response_schema={}, logical_profile="none", timeout_seconds=1, call_id="c"
        )
    assert invalid.value.code == "MODEL_PROFILE_INVALID"
    unavailable = client(None)
    assert unavailable.readiness()["reason_code"] == "PROPOSAL_BACKEND_UNAVAILABLE"
    with pytest.raises(ProposalExecutionFailure) as failure:
        invoke(unavailable)
    assert failure.value.code == "PROPOSAL_BACKEND_UNAVAILABLE"
    wrong_endpoint = DeepSeekProposalModelClient(
        "secret",
        base_url="http://example.test",
        profile_models=CONFIG["profile_models"],
    )
    assert wrong_endpoint.ready is False
    with pytest.raises(ProposalExecutionFailure) as failure:
        invoke(wrong_endpoint)
    assert failure.value.code == "PROPOSAL_BACKEND_UNAVAILABLE"


@pytest.mark.parametrize(
    ("status", "code", "retryable"),
    [(401, "PROVIDER_AUTH_FAILED", False), (429, "PROVIDER_RATE_LIMITED", True), (503, "PROVIDER_UNAVAILABLE", True)],
)
def test_http_failures_are_structured(status: int, code: str, retryable: bool) -> None:
    def opener(request, **_kwargs):
        raise HTTPError(request.full_url, status, "provider detail secret", {}, io.BytesIO())

    with pytest.raises(ProposalExecutionFailure) as failure:
        invoke(client(opener=opener))
    assert failure.value.code == code
    assert failure.value.retryable is retryable
    assert "provider detail" not in str(failure.value)
    assert failure.value.__cause__ is None
    assert failure.value.__suppress_context__ is True


def test_non_success_response_status_is_not_accepted() -> None:
    class RateLimited(Response):
        status = 429

    def opener(_request, **_kwargs):
        return RateLimited({"choices": [{"message": {"content": "{}"}}]})

    with pytest.raises(ProposalExecutionFailure) as failure:
        invoke(client(opener=opener))
    assert failure.value.code == "PROVIDER_RATE_LIMITED"


@pytest.mark.parametrize("error", [socket.timeout(), URLError(socket.timeout())])
def test_timeout_is_structured(error: Exception) -> None:
    def opener(_request, **_kwargs):
        raise error

    with pytest.raises(ProposalExecutionFailure) as failure:
        invoke(client(opener=opener))
    assert failure.value.code == "PROVIDER_TIMEOUT"
    assert failure.value.timed_out is True


@pytest.mark.parametrize(
    "envelope",
    [
        {},
        {"choices": []},
        {"choices": [{"message": {}}]},
        {"choices": [{"message": {"content": None}}]},
        {"id": 123, "choices": [{"message": {"content": "{}"}}]},
    ],
)
def test_malformed_or_empty_envelope_is_rejected(envelope: object) -> None:
    def opener(_request, **_kwargs):
        return Response(envelope)

    with pytest.raises(ProposalExecutionFailure) as failure:
        invoke(client(opener=opener))
    assert failure.value.code in {"PROVIDER_MALFORMED_ENVELOPE", "PROVIDER_EMPTY_RESPONSE"}


def test_abort_prevents_network_call() -> None:
    def opener(*_args, **_kwargs):
        raise AssertionError("network must not run")

    with pytest.raises(ProposalExecutionFailure) as failure:
        client(opener=opener).complete(
            prompt="x",
            response_schema={},
            logical_profile="fast",
            timeout_seconds=1,
            call_id="call",
            abort_requested=lambda: True,
        )
    assert failure.value.code == "PROVIDER_ABORTED"


def test_fake_returns_raw_content_and_records_schema() -> None:
    client = FakeProposalModelClient('{"schema_version":"v1","documents":[]}')
    result = client.complete(
        prompt="x", response_schema={"required": ["documents"]}, logical_profile="fast", timeout_seconds=1, call_id="c"
    )
    assert result.content.startswith("{")
    assert client.calls[0]["response_schema"] == {"required": ["documents"]}

from novel_rag.proposal_execution.endpoint_policy import endpoint_allowed


@pytest.mark.parametrize(
    ("base_url", "expected"),
    [
        ("https://api.deepseek.com", True),
        ("https://gateway.example/v1", True),
        ("http://localhost:8000", True),
        ("http://127.0.0.1:8000", True),
        ("http://127.0.0.2:8000", True),
        ("http://[::1]:8000", True),
        ("http://example.test", False),
        ("http://10.0.0.5:8000", False),
        ("file:///etc/passwd", False),
        ("ftp://example.test", False),
    ],
)
def test_endpoint_policy_allows_https_loopback_http_and_explicit_allowlist(base_url: str, expected: bool) -> None:
    assert endpoint_allowed(base_url) is expected


def test_endpoint_policy_allowlist_overrides_non_loopback_http() -> None:
    gateway = "http://internal-gateway.test"
    assert endpoint_allowed(gateway) is False
    assert endpoint_allowed(gateway, allowlist=frozenset({gateway})) is True


def test_loopback_http_endpoint_is_ready_but_plain_http_is_not() -> None:
    loopback = DeepSeekProposalModelClient(
        "secret", base_url="http://127.0.0.1:8000", profile_models=CONFIG["profile_models"],
    )
    assert loopback.ready is True
    assert loopback.readiness()["reason_code"] is None