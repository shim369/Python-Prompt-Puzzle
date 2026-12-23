from collections.abc import AsyncGenerator

import pytest
from pydantic import ValidationError

from prompt_puzzle.providers import (
    ChatChunk,
    ChatMessage,
    ChatRequest,
    ChatResult,
    LLMProvider,
    MockProvider,
    ResponseFormat,
    UpstreamUnavailableError,
    Usage,
)
from prompt_puzzle.providers.base import MAX_CONTENT_CHARS, MAX_MESSAGES, MAX_OUTPUT_TOKENS
from prompt_puzzle.providers.demo_mode import QuotaGuardedProvider

MESSAGE = ChatMessage(role="user", content="hi")
REQUEST = ChatRequest(model="default", messages=(MESSAGE,))


async def test_mock_returns_the_configured_reply_and_usage() -> None:
    usage = Usage(prompt_tokens=3, completion_tokens=2)
    provider: LLMProvider = MockProvider(reply="HELLO", usage=usage)

    results = [await provider.complete(REQUEST) for _ in range(2)]

    assert results[0] == results[1]
    assert results[0].content == "HELLO"
    assert results[0].model == "mock"
    assert results[0].provider == "mock"
    assert results[0].finish_reason == "stop"
    assert results[0].usage.total_tokens == 5


class _FixedQuota:
    def __init__(self, remaining: int) -> None:
        self.remaining = remaining

    async def try_acquire(self) -> bool:
        self.remaining -= 1
        return self.remaining >= 0


class _Upstream(MockProvider):
    """Answers like a real upstream, or fails the way a busy free tier does."""

    name = "upstream"

    def __init__(self, *, fail: bool = False) -> None:
        super().__init__(reply="real answer")
        self.fail = fail

    async def complete(self, request: ChatRequest) -> ChatResult:
        if self.fail:
            raise UpstreamUnavailableError("rate_limited")
        result = await super().complete(request)
        return result.model_copy(update={"provider": self.name, "model": "real-model"})

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatChunk]:
        if self.fail:
            raise UpstreamUnavailableError("rate_limited")
        async for chunk in super().stream(request):
            yield chunk.model_copy(update={"provider": self.name})


def _guarded(*, fail: bool = False, quota: int = 10) -> LLMProvider:
    return QuotaGuardedProvider(
        upstream=_Upstream(fail=fail), demo=MockProvider(reply="demo"), quota=_FixedQuota(quota)
    )


async def test_demo_mode_takes_over_when_the_quota_runs_out() -> None:
    provider = _guarded(quota=1)

    results = [await provider.complete(REQUEST) for _ in range(3)]

    assert [(r.provider, r.content) for r in results] == [
        ("upstream", "real answer"),
        ("mock", "demo"),
        ("mock", "demo"),
    ]
    assert results[1].model == "mock"


async def test_demo_mode_takes_over_when_the_upstream_is_unavailable() -> None:
    result = await _guarded(fail=True).complete(REQUEST)

    assert (result.provider, result.content) == ("mock", "demo")


@pytest.mark.parametrize(("fail", "quota"), [(True, 10), (False, 0)])
async def test_streams_fall_back_before_the_first_chunk(*, fail: bool, quota: int) -> None:
    chunks = [chunk async for chunk in _guarded(fail=fail, quota=quota).stream(REQUEST)]

    assert {chunk.provider for chunk in chunks} == {"mock"}
    assert "".join(chunk.content for chunk in chunks) == "demo"


async def test_streams_from_the_upstream_while_it_is_healthy() -> None:
    chunks = [chunk async for chunk in _guarded().stream(REQUEST)]

    assert {chunk.provider for chunk in chunks} == {"upstream"}
    assert "".join(chunk.content for chunk in chunks) == "real answer"
    assert chunks[-1].usage is not None


def test_usage_total_is_never_below_its_parts() -> None:
    assert Usage(prompt_tokens=2, completion_tokens=3).total_tokens == 5
    assert Usage(prompt_tokens=2, completion_tokens=3, total_tokens=9).total_tokens == 9


@pytest.mark.parametrize(
    "response_format",
    [
        {"type": "json_schema"},
        {"type": "json_object", "json_schema": {"name": "x", "schema": {}}},
        {"type": "json_schema", "json_schema": {"name": "bad name", "schema": {}}},
        {"type": "json_schema", "json_schema": {"name": "x", "schema": {"d": "x" * 9000}}},
    ],
)
def test_invalid_response_formats_are_rejected(response_format: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ResponseFormat.model_validate(response_format)


@pytest.mark.parametrize(
    "override",
    [
        {"messages": ()},
        {"messages": (MESSAGE,) * (MAX_MESSAGES + 1)},
        {"model": ""},
        {"temperature": 2.1},
        {"max_tokens": 0},
        {"max_tokens": MAX_OUTPUT_TOKENS + 1},
        {"unknown": 1},
    ],
)
def test_request_limits_are_enforced(override: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ChatRequest.model_validate({"model": "m", "messages": (MESSAGE,), **override})


def test_oversized_content_is_rejected_without_echoing_it() -> None:
    with pytest.raises(ValidationError) as error:
        ChatMessage(role="user", content="z" * (MAX_CONTENT_CHARS + 1))
    assert "zzz" not in str(error.value)
