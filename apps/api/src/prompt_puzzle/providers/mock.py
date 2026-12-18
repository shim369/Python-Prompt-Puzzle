"""Deterministic provider for tests, CI and demo mode."""

from prompt_puzzle.providers.base import ChatRequest, ChatResult, Usage


class MockProvider:
    """Returns the same reply and usage for every request, without any network access."""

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
            model=request.model,
            provider=self.name,
            finish_reason="stop",
            usage=self._usage,
        )
