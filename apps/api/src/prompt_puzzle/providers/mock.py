"""Deterministic provider for tests, CI and demo mode."""

from collections.abc import AsyncGenerator

from prompt_puzzle.providers.base import ChatChunk, ChatRequest, ChatResult, Usage

MOCK_MODEL = "mock"


class MockProvider:
    """Returns the same reply and usage for every request, without any network access.

    The model is always reported as "mock", so demo answers are never mistaken for real ones.
    """

    name = "mock"

    def __init__(
        self,
        reply: str = "This is a mock response.",
        usage: Usage = Usage(prompt_tokens=10, completion_tokens=6),  # noqa: B008 - immutable
    ) -> None:
        self._reply = reply
        self._usage = usage

    async def complete(self, request: ChatRequest) -> ChatResult:
        return ChatResult(
            content=self._reply,
            model=MOCK_MODEL,
            provider=self.name,
            finish_reason="stop",
            usage=self._usage,
        )

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatChunk]:
        for index, word in enumerate(self._reply.split(" ")):
            yield ChatChunk(
                provider=self.name, model=MOCK_MODEL, content=word if index == 0 else f" {word}"
            )
        yield ChatChunk(
            provider=self.name, model=MOCK_MODEL, finish_reason="stop", usage=self._usage
        )

    async def aclose(self) -> None:
        return None
