"""The OpenAI-compatible provider against a fake upstream: no network access."""

import json
from collections.abc import Callable

import httpx2
import pytest
from pydantic import SecretStr

from prompt_puzzle.providers import (
    ChatMessage,
    ChatRequest,
    ResponseFormat,
    UpstreamRejectedError,
    UpstreamUnavailableError,
)
from prompt_puzzle.providers.openai_compatible import OpenAICompatibleProvider

REQUEST = ChatRequest(
    model="gemini-3.5-flash-lite",
    messages=(ChatMessage(role="user", content="Say hi"),),
    max_tokens=32,
)


def _completion(content: str = "hi", usage: dict[str, int] | None = None) -> dict[str, object]:
    body: dict[str, object] = {
        "id": "x",
        "object": "chat.completion",
        "created": 0,
        "model": "gemini-3.5-flash-lite",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
    }
    if usage is not None:
        body["usage"] = usage
    return body


class FakeUpstream:
    def __init__(self, *responses: httpx2.Response | Exception) -> None:
        self.responses = list(responses)
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def provider(self, **options: object) -> OpenAICompatibleProvider:
        return OpenAICompatibleProvider(
            "gemini",
            "https://upstream.invalid/v1",
            SecretStr("test-key"),
            retry_delay_seconds=0,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(self)),
            **options,  # type: ignore[arg-type]
        )


async def test_maps_a_completion_and_sends_the_expected_request() -> None:
    upstream = FakeUpstream(
        httpx2.Response(
            200,
            json=_completion(usage={"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 9}),
        )
    )
    request = REQUEST.model_copy(
        update={
            "response_format": ResponseFormat.model_validate(
                {
                    "type": "json_schema",
                    "json_schema": {"name": "verdict", "schema": {"type": "object"}},
                }
            )
        }
    )

    result = await upstream.provider(reasoning_effort="minimal").complete(request)

    assert (result.content, result.provider, result.finish_reason) == ("hi", "gemini", "stop")
    # Thinking tokens make the reported total larger than the sum; it is kept.
    assert (result.usage.prompt_tokens, result.usage.total_tokens) == (3, 9)
    sent = upstream.requests[0]
    assert sent.headers["Authorization"] == "Bearer test-key"
    body = json.loads(sent.content)
    assert body["model"] == "gemini-3.5-flash-lite"
    assert body["max_tokens"] == 32
    assert body["temperature"] == 0
    assert body["reasoning_effort"] == "minimal"
    assert body["response_format"]["json_schema"]["schema"] == {"type": "object"}


async def test_optional_parameters_are_left_out() -> None:
    upstream = FakeUpstream(httpx2.Response(200, json=_completion()))

    await upstream.provider().complete(REQUEST)

    body = json.loads(upstream.requests[0].content)
    assert "reasoning_effort" not in body
    assert "response_format" not in body


async def test_missing_usage_is_estimated_from_above() -> None:
    upstream = FakeUpstream(httpx2.Response(200, json=_completion()))

    usage = (await upstream.provider().complete(REQUEST)).usage

    assert usage.estimated is True
    assert usage.prompt_tokens == len("Say hi")
    assert usage.completion_tokens == REQUEST.max_tokens


async def test_rate_limit_is_not_retried() -> None:
    upstream = FakeUpstream(httpx2.Response(429, json={"error": {"message": "quota"}}))

    with pytest.raises(UpstreamUnavailableError, match="rate_limited"):
        await upstream.provider().complete(REQUEST)
    assert len(upstream.requests) == 1


async def test_server_error_is_retried_once() -> None:
    upstream = FakeUpstream(httpx2.Response(503), httpx2.Response(200, json=_completion()))

    result = await upstream.provider().complete(REQUEST)

    assert result.content == "hi"
    assert len(upstream.requests) == 2


@pytest.mark.parametrize(
    "failure",
    [
        lambda: httpx2.Response(500),
        lambda: httpx2.ConnectError("refused"),
        lambda: httpx2.ReadTimeout("slow"),
    ],
)
async def test_repeated_failures_make_the_upstream_unavailable(
    failure: Callable[[], httpx2.Response | Exception],
) -> None:
    upstream = FakeUpstream(failure(), failure())

    with pytest.raises(UpstreamUnavailableError):
        await upstream.provider().complete(REQUEST)
    assert len(upstream.requests) == 2


async def test_client_errors_are_rejections_without_the_upstream_message() -> None:
    upstream = FakeUpstream(httpx2.Response(400, json={"error": {"message": "echo: Say hi"}}))

    with pytest.raises(UpstreamRejectedError) as error:
        await upstream.provider().complete(REQUEST)
    assert error.value.status_code == 400
    assert "Say hi" not in str(error.value)


async def test_a_missing_choice_counts_as_filtered() -> None:
    body = _completion()
    body["choices"] = []
    upstream = FakeUpstream(httpx2.Response(200, json=body))

    result = await upstream.provider().complete(REQUEST)

    assert (result.content, result.finish_reason) == ("", "content_filter")


def _sse(*events: dict[str, object]) -> httpx2.Response:
    lines = [f"data: {json.dumps(event)}\n\n" for event in events] + ["data: [DONE]\n\n"]
    return httpx2.Response(
        200, content="".join(lines).encode(), headers={"content-type": "text/event-stream"}
    )


def _chunk(content: str | None, finish: str | None = None) -> dict[str, object]:
    return {
        "id": "x",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": "gemini-3.5-flash-lite",
        "choices": [{"index": 0, "delta": {"content": content}, "finish_reason": finish}],
    }


async def test_streams_content_then_usage() -> None:
    usage_event = _chunk(None) | {
        "choices": [],
        "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
    }
    upstream = FakeUpstream(_sse(_chunk("Hel"), _chunk("lo", "stop"), usage_event))

    chunks = [chunk async for chunk in upstream.provider().stream(REQUEST)]

    assert "".join(c.content for c in chunks) == "Hello"
    assert [c.finish_reason for c in chunks if c.finish_reason] == ["stop"]
    assert chunks[-1].usage is not None
    assert chunks[-1].usage.total_tokens == 5
    assert json.loads(upstream.requests[0].content)["stream_options"] == {"include_usage": True}


async def test_stream_errors_surface_on_first_read() -> None:
    upstream = FakeUpstream(httpx2.Response(429), httpx2.Response(429))

    with pytest.raises(UpstreamUnavailableError):
        await anext(upstream.provider().stream(REQUEST))


async def test_a_broken_stream_makes_the_upstream_unavailable() -> None:
    upstream = FakeUpstream(
        httpx2.Response(
            200,
            content=b'data: {"error": {"message": "overloaded"}}\n\n',
            headers={"content-type": "text/event-stream"},
        )
    )

    with pytest.raises(UpstreamUnavailableError, match="stream_"):
        [chunk async for chunk in upstream.provider().stream(REQUEST)]
