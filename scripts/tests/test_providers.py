"""Offline tests for the provider boundary."""

import json
from typing import Any

import pytest

from you_bench.providers import (
    ROUTE_GLM53,
    ROUTE_GLM54,
    OpenAICompatProvider,
    ProviderHTTPStatus,
    ProviderMalformedResponse,
    ProviderQuotaExhausted,
    ProviderTimeout,
    TransportResponse,
)

FAKE_KEY = "test-key-not-a-secret"


class FakeTransport:
    """A transport that records its calls and replays one canned response."""

    def __init__(self, response: TransportResponse | Exception) -> None:
        """Store the response or the exception the transport will raise."""
        self.response = response
        self.calls: list[tuple[str, dict[str, str], bytes, float]] = []

    def __call__(
        self,
        url: str,
        headers: dict[str, str],
        body: bytes,
        timeout: float,
    ) -> TransportResponse:
        """Record the call and return or raise the canned response."""
        self.calls.append((url, headers, body, timeout))
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def _completion(served_model: str = "glm-5.4", content: str = "hello") -> TransportResponse:
    payload: dict[str, Any] = {
        "id": "chatcmpl-1",
        "model": served_model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 11, "completion_tokens": 3, "total_tokens": 14},
    }
    return TransportResponse(status_code=200, body=json.dumps(payload).encode("utf-8"))


def _provider(transport: FakeTransport, model: str = "glm-5.4") -> OpenAICompatProvider:
    return OpenAICompatProvider(
        base_url="http://127.0.0.1:3457/v1",
        model=model,
        api_key=FAKE_KEY,
        timeout_seconds=12.5,
        transport=transport,
    )


def test_route_constants_are_stable() -> None:
    assert ROUTE_GLM54 == "zai,glm-5.4"
    assert ROUTE_GLM53 == "zai,glm-5.3"


def test_complete_text_returns_text_served_model_and_usage() -> None:
    transport = FakeTransport(_completion())
    result = _provider(transport).complete_text("ping", system="be terse", max_tokens=32)
    assert result.text == "hello"
    assert result.served_model == "glm-5.4"
    assert result.requested_model == "glm-5.4"
    assert result.usage["total_tokens"] == 14
    assert result.raw_response["id"] == "chatcmpl-1"


def test_complete_text_posts_to_the_chat_completions_url() -> None:
    transport = FakeTransport(_completion())
    _provider(transport).complete_text("ping", system="be terse", max_tokens=32)
    url, headers, body, timeout = transport.calls[0]
    assert url == "http://127.0.0.1:3457/v1/chat/completions"
    assert headers["Authorization"] == f"Bearer {FAKE_KEY}"
    assert timeout == 12.5
    payload = json.loads(body)
    assert payload["model"] == "glm-5.4"
    assert payload["max_tokens"] == 32
    assert payload["messages"][0] == {"role": "system", "content": "be terse"}
    assert payload["messages"][1] == {"role": "user", "content": "ping"}


def test_served_model_is_taken_from_the_response_body() -> None:
    transport = FakeTransport(_completion(served_model="glm-5.3"))
    result = _provider(transport, model="glm-5.4").complete_text("ping")
    assert result.served_model == "glm-5.3"
    assert result.requested_model == "glm-5.4"


def test_response_without_a_served_model_is_rejected() -> None:
    payload = {"choices": [{"message": {"content": "hello"}}]}
    transport = FakeTransport(TransportResponse(status_code=200, body=json.dumps(payload).encode()))
    with pytest.raises(ProviderMalformedResponse):
        _provider(transport).complete_text("ping")


def test_response_without_choices_is_rejected() -> None:
    transport = FakeTransport(TransportResponse(status_code=200, body=b'{"model": "glm-5.4"}'))
    with pytest.raises(ProviderMalformedResponse):
        _provider(transport).complete_text("ping")


def test_invalid_json_is_rejected() -> None:
    transport = FakeTransport(TransportResponse(status_code=200, body=b"not json"))
    with pytest.raises(ProviderMalformedResponse):
        _provider(transport).complete_text("ping")


def test_http_error_status_is_reported() -> None:
    transport = FakeTransport(TransportResponse(status_code=503, body=b"upstream unavailable"))
    with pytest.raises(ProviderHTTPStatus) as error:
        _provider(transport).complete_text("ping")
    assert error.value.status_code == 503


def test_transport_timeout_is_reported() -> None:
    transport = FakeTransport(TimeoutError("slow"))
    with pytest.raises(ProviderTimeout):
        _provider(transport).complete_text("ping")


def test_describe_image_embeds_a_data_url() -> None:
    transport = FakeTransport(_completion(content="a red cube"))
    result = _provider(transport).describe_image("QUJD", "image/png", "what is this")
    assert result.text == "a red cube"
    payload = json.loads(transport.calls[0][2])
    content = payload["messages"][0]["content"]
    assert content[0] == {"type": "text", "text": "what is this"}
    assert content[1]["image_url"]["url"] == "data:image/png;base64,QUJD"


def test_the_api_key_is_never_exposed() -> None:
    body = json.dumps({"error": f"key {FAKE_KEY} rejected"}).encode("utf-8")
    transport = FakeTransport(TransportResponse(status_code=401, body=body))
    provider = _provider(transport)
    assert FAKE_KEY not in repr(provider)
    with pytest.raises(ProviderHTTPStatus) as error:
        provider.complete_text("ping")
    assert FAKE_KEY not in str(error.value)


def test_the_api_key_header_is_omitted_without_a_key() -> None:
    transport = FakeTransport(_completion())
    provider = OpenAICompatProvider(
        base_url="http://127.0.0.1:3457/v1",
        model="glm-5.4",
        transport=transport,
    )
    provider.complete_text("ping")
    assert "Authorization" not in transport.calls[0][1]


def test_a_spent_usage_window_raises_a_quota_error_with_the_reset_time() -> None:
    body = json.dumps(
        {
            "error": {
                "code": "429",
                "message": (
                    "Usage limit reached for 5 hour. Your limit will reset at 2026-11-23 17:08:16"
                ),
            }
        }
    ).encode("utf-8")
    transport = FakeTransport(TransportResponse(status_code=429, body=body))
    provider = _provider(transport)

    with pytest.raises(ProviderQuotaExhausted) as error:
        provider.complete_text("ping")

    assert error.value.reset_at == "2026-11-23 17:08:16"
    assert "reset at 2026-11-23 17:08:16" in str(error.value)
