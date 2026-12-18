"""One provider for every upstream that speaks the OpenAI API. Implemented in phase 2."""

from pydantic import SecretStr

from prompt_puzzle.providers.base import ChatRequest, ChatResult


class OpenAICompatibleProvider:
    """Gemini API and Ollama differ only in name, base URL and API key."""

    def __init__(self, name: str, base_url: str, api_key: SecretStr | None = None) -> None:
        self.name = name
        self._base_url = base_url
        self._api_key = api_key

    async def complete(self, request: ChatRequest) -> ChatResult:
        raise NotImplementedError("OpenAICompatibleProvider is implemented in phase 2")
