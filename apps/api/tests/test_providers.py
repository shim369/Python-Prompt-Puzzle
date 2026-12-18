import pytest
from pydantic import ValidationError

from prompt_puzzle.providers import ChatMessage, ChatRequest, LLMProvider, MockProvider, Usage
from prompt_puzzle.providers.base import MAX_CONTENT_CHARS, MAX_MESSAGES, MAX_OUTPUT_TOKENS
from prompt_puzzle.providers.demo_mode import QuotaGuardedProvider
from prompt_puzzle.providers.openai_compatible import OpenAICompatibleProvider

MESSAGE = ChatMessage(role="user", content="hi")
REQUEST = ChatRequest(model="default", messages=(MESSAGE,))


async def test_mock_returns_the_configured_reply_and_usage() -> None:
    usage = Usage(prompt_tokens=3, completion_tokens=2)
    provider: LLMProvider = MockProvider(reply="HELLO", usage=usage)

    results = [await provider.complete(REQUEST) for _ in range(2)]

    assert results[0] == results[1]
    assert results[0].content == "HELLO"
    assert results[0].model == "default"
    assert results[0].provider == "mock"
    assert results[0].finish_reason == "stop"
    assert results[0].usage.total_tokens == 5


async def test_unimplemented_provider_fails_loudly() -> None:
    provider: LLMProvider = OpenAICompatibleProvider("ollama", "http://localhost:11434/v1")

    with pytest.raises(NotImplementedError):
        await provider.complete(REQUEST)


class _FixedQuota:
    def __init__(self, remaining: int) -> None:
        self.remaining = remaining

    async def try_acquire(self) -> bool:
        self.remaining -= 1
        return self.remaining >= 0


class _UpstreamStub(MockProvider):
    name = "upstream"


async def test_demo_mode_takes_over_when_the_quota_runs_out() -> None:
    provider: LLMProvider = QuotaGuardedProvider(
        upstream=_UpstreamStub(reply="real"), demo=MockProvider(reply="demo"), quota=_FixedQuota(1)
    )

    results = [await provider.complete(REQUEST) for _ in range(3)]

    assert [(r.provider, r.content) for r in results] == [
        ("upstream", "real"),
        ("mock", "demo"),
        ("mock", "demo"),
    ]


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
