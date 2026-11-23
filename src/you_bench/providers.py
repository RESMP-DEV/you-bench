"""Provider boundary for you-bench.

A provider resolves a requested model to a live route, calls that route, and
records both the requested and the served model so a receipt can prove what was
actually measured. The transport is injectable so lane adapters and tests can
run without a network call.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

ROUTE_GLM54 = "zai,glm-5.4"
ROUTE_GLM53 = "zai,glm-5.3"

DEFAULT_TIMEOUT_SECONDS = 120.0

MAX_ERROR_DETAIL_CHARS = 200


def expected_served_model(route: str) -> str:
    """Return the model name a route is expected to serve.

    A route may carry a provider prefix such as "zai,glm-5.4". The upstream
    response reports the bare model name, so the prefix is stripped. The
    comparison is what keeps a silently substituted model from being scored
    as the requested one.
    """
    if "," in route:
        return route.split(",", 1)[1].strip()
    return route.strip()


class ProviderError(RuntimeError):
    """Base class for every provider failure."""


class ProviderTimeout(ProviderError):
    """The provider call exceeded its timeout budget."""


class ProviderHTTPStatus(ProviderError):
    """The provider answered with a non-success HTTP status."""

    def __init__(self, status_code: int, detail: str = "") -> None:
        """Record the HTTP status code alongside the failure message."""
        super().__init__(f"HTTP {status_code}: {detail}" if detail else f"HTTP {status_code}")
        self.status_code = status_code


class ProviderMalformedResponse(ProviderError):
    """The provider response could not be interpreted as a chat completion."""


class ProviderQuotaExhausted(ProviderError):
    """The provider reported that a usage window is spent.

    A coding plan window carries a reset time, so the lane can stop instead of
    spending minutes on requests that cannot succeed.
    """

    def __init__(self, detail: str = "", reset_at: str = "") -> None:
        """Record the provider message and the advertised window reset time."""
        message = f"provider quota exhausted: {detail}" if detail else "provider quota exhausted"
        super().__init__(message)
        self.reset_at = reset_at
        self.detail = detail


@dataclass(frozen=True)
class ChatRequest:
    """A single chat request in OpenAI-compatible message form."""

    model: str
    messages: list[dict[str, Any]]
    max_tokens: int | None = None
    temperature: float | None = None
    metadata: dict[str, str] = field(default_factory=dict)

    def payload(self) -> dict[str, Any]:
        """Return the request body sent to the provider."""
        body: dict[str, Any] = {"model": self.model, "messages": self.messages}
        if self.max_tokens is not None:
            body["max_tokens"] = self.max_tokens
        if self.temperature is not None:
            body["temperature"] = self.temperature
        if self.metadata:
            body["metadata"] = dict(self.metadata)
        return body

    @classmethod
    def text(
        cls,
        model: str,
        prompt: str,
        system: str | None = None,
        max_tokens: int | None = None,
    ) -> ChatRequest:
        """Build a text-only chat request."""
        messages: list[dict[str, Any]] = []
        if system is not None:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        return cls(model=model, messages=messages, max_tokens=max_tokens)

    @classmethod
    def image(
        cls,
        model: str,
        image_base64: str,
        image_mime: str,
        prompt: str,
        max_tokens: int | None = None,
    ) -> ChatRequest:
        """Build an image-plus-text chat request."""
        content: list[dict[str, Any]] = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:{image_mime};base64,{image_base64}"}},
        ]
        messages: list[dict[str, Any]] = [{"role": "user", "content": content}]
        return cls(model=model, messages=messages, max_tokens=max_tokens)


@dataclass(frozen=True)
class ProviderResult:
    """The outcome of one provider call."""

    text: str
    raw_response: dict[str, Any]
    served_model: str
    usage: dict[str, Any]
    requested_model: str = ""


@dataclass(frozen=True)
class TransportResponse:
    """A raw HTTP response as seen by the provider."""

    status_code: int
    body: bytes
    headers: dict[str, str] = field(default_factory=dict)


Transport = Callable[[str, dict[str, str], bytes, float], TransportResponse]


def urllib_transport(
    url: str, headers: dict[str, str], body: bytes, timeout: float
) -> TransportResponse:
    """Send one HTTP POST with `urllib.request` and return the raw response."""
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            status = int(getattr(response, "status", 200) or 200)
            response_headers = dict(response.headers.items()) if response.headers else {}
            return TransportResponse(status_code=status, body=raw, headers=response_headers)
    except urllib.error.HTTPError as error:
        error_headers = dict(error.headers.items()) if error.headers else {}
        return TransportResponse(
            status_code=int(error.code), body=error.read(), headers=error_headers
        )
    except urllib.error.URLError as error:
        if isinstance(error.reason, TimeoutError):
            raise ProviderTimeout(f"provider request timed out after {timeout} seconds") from error
        raise ProviderError(f"provider request failed: {error.reason}") from error
    except TimeoutError as error:
        raise ProviderTimeout(f"provider request timed out after {timeout} seconds") from error


class OpenAICompatProvider:
    """A provider speaking the OpenAI-compatible chat completions protocol.

    The provider never prints or logs the API key: the key is only ever placed
    in the request header, and it is redacted from every error message.
    """

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str | None = None,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        transport: Transport = urllib_transport,
        max_retries: int = 0,
        retry_backoff_seconds: float = 1.0,
        max_retry_wait_seconds: float = 60.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Create a provider bound to one base URL and one requested model."""
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_seconds = timeout_seconds
        self._api_key = api_key
        self._transport = transport
        self.max_retries = max_retries
        self.retry_backoff_seconds = retry_backoff_seconds
        self.max_retry_wait_seconds = max_retry_wait_seconds
        self._sleep = sleep

    def __repr__(self) -> str:
        """Return a representation that never exposes the API key."""
        return (
            f"OpenAICompatProvider(base_url={self.base_url!r}, model={self.model!r}, api_key='***')"
        )

    @property
    def chat_completions_url(self) -> str:
        """Return the URL the provider posts chat completions to."""
        return f"{self.base_url}/chat/completions"

    def complete_text(
        self,
        prompt: str,
        system: str | None = None,
        max_tokens: int | None = None,
    ) -> ProviderResult:
        """Run a text completion and return the provider result."""
        request = ChatRequest.text(
            model=self.model,
            prompt=prompt,
            system=system,
            max_tokens=max_tokens,
        )
        return self._send(request)

    def describe_image(self, image_base64: str, image_mime: str, prompt: str) -> ProviderResult:
        """Run an image description request and return the provider result."""
        request = ChatRequest.image(
            model=self.model,
            image_base64=image_base64,
            image_mime=image_mime,
            prompt=prompt,
        )
        return self._send(request)

    def _send(self, request: ChatRequest) -> ProviderResult:
        body = json.dumps(request.payload()).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self._api_key is not None:
            headers["Authorization"] = f"Bearer {self._api_key}"
        attempts = self.max_retries + 1
        for attempt in range(attempts):
            try:
                response = self._transport(
                    self.chat_completions_url,
                    headers,
                    body,
                    self.timeout_seconds,
                )
            except TimeoutError as error:
                if attempt + 1 < attempts:
                    self._sleep(self.retry_backoff_seconds * (attempt + 1))
                    continue
                raise ProviderTimeout(
                    f"provider request timed out after {self.timeout_seconds} seconds"
                ) from error
            if response.status_code < 400:
                payload = self._parse(response.body)
                return self._to_result(payload, request)
            if response.status_code not in (429, 500, 502, 503, 504) or attempt + 1 >= attempts:
                if response.status_code == 429:
                    quota = self._quota_exhausted(response)
                    if quota is not None:
                        raise quota
                raise ProviderHTTPStatus(response.status_code, self._redact(self._detail(response)))
            self._sleep(self._retry_wait(response, attempt))
        raise ProviderError("provider retries exhausted")

    def _retry_wait(self, response: TransportResponse, attempt: int) -> float:
        header_wait = response.headers.get("Retry-After", "")
        wait = 0.0
        if header_wait:
            try:
                wait = float(header_wait)
            except ValueError:
                wait = 0.0
        if wait <= 0.0:
            try:
                payload = json.loads(response.body.decode("utf-8"))
                details = payload.get("error", {}).get("details", [])
                if isinstance(details, list) and details:
                    wait = float(details[0].get("retry_after_ms", 0)) / 1000.0
            except (
                UnicodeDecodeError,
                json.JSONDecodeError,
                AttributeError,
                TypeError,
                ValueError,
            ):
                wait = 0.0
        if wait <= 0.0:
            wait = self.retry_backoff_seconds * (2**attempt)
        return min(wait, self.max_retry_wait_seconds)

    def _quota_exhausted(self, response: TransportResponse) -> ProviderQuotaExhausted | None:
        """Return a quota error when the body reports a spent usage window."""
        try:
            payload = json.loads(response.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        message = str(payload.get("error", {}).get("message", ""))
        if "usage limit" not in message.lower() and "quota" not in message.lower():
            return None
        if "reset" not in message.lower() and "insufficient balance" not in message.lower():
            return None
        reset_at = ""
        lowered = message.lower()
        marker = lowered.find("reset at ")
        if marker >= 0:
            reset_at = message[marker + len("reset at ") :].strip().rstrip(".")
        return ProviderQuotaExhausted(message, reset_at)

    def _parse(self, body: bytes) -> dict[str, Any]:
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ProviderMalformedResponse("provider response body was not valid JSON") from error
        if not isinstance(payload, dict):
            raise ProviderMalformedResponse("provider response body was not a JSON object")
        return payload

    def _to_result(self, payload: dict[str, Any], request: ChatRequest) -> ProviderResult:
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ProviderMalformedResponse("provider response contained no choices")
        first = choices[0]
        if not isinstance(first, dict):
            raise ProviderMalformedResponse("provider response choice was not an object")
        message = first.get("message")
        if not isinstance(message, dict):
            raise ProviderMalformedResponse("provider response choice carried no message")
        content = message.get("content")
        if not isinstance(content, str):
            raise ProviderMalformedResponse("provider response message carried no text content")
        served_model = payload.get("model")
        if not isinstance(served_model, str) or not served_model:
            raise ProviderMalformedResponse("provider response reported no served model")
        usage = payload.get("usage")
        if not isinstance(usage, dict):
            usage = {}
        return ProviderResult(
            text=content,
            raw_response=payload,
            served_model=served_model,
            usage=usage,
            requested_model=request.model,
        )

    def _detail(self, response: TransportResponse) -> str:
        text = response.body.decode("utf-8", errors="replace").strip()
        if not text:
            return "provider returned an empty error body"
        return text[:MAX_ERROR_DETAIL_CHARS]

    def _redact(self, text: str) -> str:
        if self._api_key and self._api_key in text:
            return text.replace(self._api_key, "***")
        return text
