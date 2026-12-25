"""Calls the real Gemini API. Never run in CI: `uv run --env-file .env pytest -m external`."""

import os
from collections.abc import AsyncIterator

import pytest
from pydantic import SecretStr

from prompt_puzzle.providers import ChatRequest, ResponseFormat
from prompt_puzzle.providers.openai_compatible import OpenAICompatibleProvider

pytestmark = pytest.mark.external

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
# Read at collection: the autouse fixture in conftest.py removes PP_* variables before each
# test, so reading the key inside a fixture would always skip.
GEMINI_KEY = os.environ.get("PP_GEMINI_API_KEY")


@pytest.fixture
async def gemini() -> AsyncIterator[OpenAICompatibleProvider]:
    if not GEMINI_KEY:
        pytest.skip("PP_GEMINI_API_KEY is not set")
    provider = OpenAICompatibleProvider(
        "gemini", GEMINI_URL, SecretStr(GEMINI_KEY), reasoning_effort="minimal"
    )
    yield provider
    await provider.aclose()


def _request(content: str, **options: object) -> ChatRequest:
    return ChatRequest.model_validate(
        {
            "model": os.environ.get("PP_GEMINI_TEST_MODEL", "gemini-3.5-flash-lite"),
            "messages": [{"role": "user", "content": content}],
            **options,
        }
    )


async def test_short_max_tokens_still_produce_an_answer(gemini: OpenAICompatibleProvider) -> None:
    """Thinking cannot be turned off on Gemini 3+; it must not use up a small max_tokens."""
    result = await gemini.complete(_request("Reply with the single word: PONG", max_tokens=16))

    assert "PONG" in result.content.upper()
    assert result.usage.estimated is False


async def test_structured_output(gemini: OpenAICompatibleProvider) -> None:
    schema = {
        "type": "object",
        "properties": {"pass": {"type": "boolean"}, "reason": {"type": "string"}},
        "required": ["pass", "reason"],
    }
    response_format = ResponseFormat.model_validate(
        {"type": "json_schema", "json_schema": {"name": "verdict", "schema": schema}}
    )
    request = _request('Is "ABC" all upper case?', response_format=response_format, max_tokens=128)

    result = await gemini.complete(request)

    assert '"pass"' in result.content


async def test_streaming_reports_usage(gemini: OpenAICompatibleProvider) -> None:
    chunks = [chunk async for chunk in gemini.stream(_request("Count from 1 to 5."))]

    assert any(chunk.usage for chunk in chunks)
