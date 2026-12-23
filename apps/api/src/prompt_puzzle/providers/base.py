"""The provider interface and the provider-neutral types it exchanges."""

import json
from collections.abc import AsyncGenerator
from typing import Annotated, Any, Literal, Protocol, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_MESSAGES = 50
MAX_CONTENT_CHARS = 20_000
MAX_OUTPUT_TOKENS = 4_096
MAX_SCHEMA_CHARS = 8_000

FinishReason = Literal["stop", "length", "content_filter"]


class _Model(BaseModel):
    # hide_input_in_errors keeps prompt text out of validation error messages.
    model_config = ConfigDict(
        frozen=True, extra="forbid", hide_input_in_errors=True, populate_by_name=True
    )


class ChatMessage(_Model):
    role: Literal["system", "user", "assistant"]
    content: Annotated[str, Field(max_length=MAX_CONTENT_CHARS)]


class JsonSchemaFormat(_Model):
    name: Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
    # "schema" would shadow a BaseModel attribute, hence the alias.
    json_schema: Annotated[dict[str, Any], Field(alias="schema")]
    strict: bool | None = None

    @model_validator(mode="after")
    def _limit_schema_size(self) -> Self:
        if len(json.dumps(self.json_schema)) > MAX_SCHEMA_CHARS:
            raise ValueError(f"schema must be at most {MAX_SCHEMA_CHARS} characters as JSON")
        return self


class ResponseFormat(_Model):
    """Structured output request, in the OpenAI wire format."""

    type: Literal["text", "json_object", "json_schema"]
    json_schema: JsonSchemaFormat | None = None

    @model_validator(mode="after")
    def _schema_only_for_json_schema(self) -> Self:
        if (self.type == "json_schema") != (self.json_schema is not None):
            raise ValueError("json_schema is required exactly when type is json_schema")
        return self


class ChatRequest(_Model):
    model: Annotated[str, Field(min_length=1, max_length=100)]
    messages: Annotated[tuple[ChatMessage, ...], Field(min_length=1, max_length=MAX_MESSAGES)]
    temperature: Annotated[float, Field(ge=0, le=2)] = 0.0
    max_tokens: Annotated[int, Field(ge=1, le=MAX_OUTPUT_TOKENS)] = 256
    response_format: ResponseFormat | None = None


class Usage(_Model):
    prompt_tokens: Annotated[int, Field(ge=0)]
    completion_tokens: Annotated[int, Field(ge=0)]
    # Upstreams may report more than the sum, for example when thinking tokens are billed.
    total_tokens: Annotated[int, Field(ge=0)] = 0
    # True when the upstream reported nothing and the numbers are an upper-bound guess.
    estimated: bool = False

    @model_validator(mode="after")
    def _total_covers_parts(self) -> Self:
        parts = self.prompt_tokens + self.completion_tokens
        if self.total_tokens < parts:
            object.__setattr__(self, "total_tokens", parts)
        return self


def estimate_usage(request: ChatRequest) -> Usage:
    """Upper bound used when an upstream omits usage, so that quotas err on the safe side.

    A token is never shorter than one character, and the output cannot exceed max_tokens.
    """
    prompt_chars = sum(len(message.content) for message in request.messages)
    return Usage(prompt_tokens=prompt_chars, completion_tokens=request.max_tokens, estimated=True)


class ChatResult(_Model):
    content: str
    model: str
    # Which provider answered; differs from the requested one in demo mode.
    provider: str
    finish_reason: FinishReason
    usage: Usage


class ChatChunk(_Model):
    """One streamed piece. The last chunk carries finish_reason and, if known, usage."""

    provider: str
    model: str
    content: str = ""
    finish_reason: FinishReason | None = None
    usage: Usage | None = None


class ProviderError(Exception):
    """Base class. Messages never include upstream response bodies, which may echo prompts."""


class UpstreamUnavailableError(ProviderError):
    """Rate limited, overloaded, timed out or unreachable: worth answering in demo mode."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class UpstreamRejectedError(ProviderError):
    """The upstream refused this particular request (for example 400). Retrying won't help."""

    def __init__(self, status_code: int) -> None:
        super().__init__(f"upstream returned {status_code}")
        self.status_code = status_code


class LLMProvider(Protocol):
    """What the gateway needs from an upstream LLM."""

    @property
    def name(self) -> str:
        """Short identifier for logs, metrics and the audit log."""
        ...

    async def complete(self, request: ChatRequest) -> ChatResult:
        """Run one non-streaming chat completion."""
        ...

    def stream(self, request: ChatRequest) -> AsyncGenerator[ChatChunk]:
        """Stream a chat completion. Errors before the first chunk are raised on first read."""
        ...

    async def aclose(self) -> None:
        """Release network resources."""
        ...
