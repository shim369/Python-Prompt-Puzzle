"""The provider interface and the provider-neutral types it exchanges."""

from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

MAX_MESSAGES = 50
MAX_CONTENT_CHARS = 20_000
MAX_OUTPUT_TOKENS = 4_096


class _Model(BaseModel):
    # hide_input_in_errors keeps prompt text out of validation error messages.
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


class ChatMessage(_Model):
    role: Literal["system", "user", "assistant"]
    content: Annotated[str, Field(max_length=MAX_CONTENT_CHARS)]


class ChatRequest(_Model):
    model: Annotated[str, Field(min_length=1, max_length=100)]
    messages: Annotated[tuple[ChatMessage, ...], Field(min_length=1, max_length=MAX_MESSAGES)]
    temperature: Annotated[float, Field(ge=0, le=2)] = 0.0
    max_tokens: Annotated[int, Field(ge=1, le=MAX_OUTPUT_TOKENS)] = 256


class Usage(_Model):
    prompt_tokens: Annotated[int, Field(ge=0)]
    completion_tokens: Annotated[int, Field(ge=0)]

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


class ChatResult(_Model):
    content: str
    model: str
    # Which provider answered; differs from the requested one in demo mode.
    provider: str
    finish_reason: Literal["stop", "length", "content_filter"]
    usage: Usage


class LLMProvider(Protocol):
    """What the gateway needs from an upstream LLM. Streaming is added in phase 2."""

    @property
    def name(self) -> str:
        """Short identifier for logs and metrics."""
        ...

    async def complete(self, request: ChatRequest) -> ChatResult:
        """Run one non-streaming chat completion."""
        ...
