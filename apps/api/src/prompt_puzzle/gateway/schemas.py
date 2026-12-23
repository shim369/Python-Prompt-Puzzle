"""OpenAI Chat Completions wire format (the subset this gateway supports)."""

import time
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from prompt_puzzle.providers import ChatChunk, ChatRequest, ChatResult, Usage
from prompt_puzzle.providers.base import MAX_OUTPUT_TOKENS, FinishReason


class StreamOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    include_usage: bool = False


class ChatCompletionRequest(ChatRequest):
    """Unknown fields are rejected rather than silently ignored."""

    max_tokens: Annotated[int, Field(ge=1, le=MAX_OUTPUT_TOKENS)] | None = None  # type: ignore[assignment]
    max_completion_tokens: Annotated[int, Field(ge=1, le=MAX_OUTPUT_TOKENS)] | None = None
    stream: bool = False
    stream_options: StreamOptions | None = None

    def to_chat_request(self) -> ChatRequest:
        fields = self.model_dump(
            include={"model", "messages", "temperature", "response_format"},
            by_alias=True,
            exclude_none=True,
        )
        max_tokens = self.max_completion_tokens or self.max_tokens
        if max_tokens is not None:
            fields["max_tokens"] = max_tokens
        return ChatRequest.model_validate(fields)


class UsageOut(BaseModel):
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int

    @classmethod
    def of(cls, usage: Usage) -> UsageOut:
        return cls(
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            total_tokens=usage.total_tokens,
        )


class AssistantMessage(BaseModel):
    role: Literal["assistant"] = "assistant"
    content: str


class Choice(BaseModel):
    index: int = 0
    message: AssistantMessage
    finish_reason: FinishReason


class ChatCompletion(BaseModel):
    id: str
    object: Literal["chat.completion"] = "chat.completion"
    created: int
    model: str
    choices: list[Choice]
    usage: UsageOut

    @classmethod
    def of(cls, result: ChatResult) -> ChatCompletion:
        return cls(
            id=new_completion_id(),
            created=int(time.time()),
            model=result.model,
            choices=[
                Choice(
                    message=AssistantMessage(content=result.content),
                    finish_reason=result.finish_reason,
                )
            ],
            usage=UsageOut.of(result.usage),
        )


class Delta(BaseModel):
    role: Literal["assistant"] | None = None
    content: str | None = None


class ChunkChoice(BaseModel):
    index: int = 0
    delta: Delta
    finish_reason: FinishReason | None = None


class ChatCompletionChunk(BaseModel):
    id: str
    object: Literal["chat.completion.chunk"] = "chat.completion.chunk"
    created: int
    model: str
    choices: list[ChunkChoice]
    usage: UsageOut | None = None

    @classmethod
    def of(cls, completion_id: str, chunk: ChatChunk, *, first: bool) -> ChatCompletionChunk:
        return cls(
            id=completion_id,
            created=int(time.time()),
            model=chunk.model,
            choices=[
                ChunkChoice(
                    delta=Delta(role="assistant" if first else None, content=chunk.content or None),
                    finish_reason=chunk.finish_reason,
                )
            ],
        )

    @classmethod
    def usage_only(cls, completion_id: str, model: str, usage: Usage) -> ChatCompletionChunk:
        return cls(
            id=completion_id,
            created=int(time.time()),
            model=model,
            choices=[],
            usage=UsageOut.of(usage),
        )


class ModelCard(BaseModel):
    id: str
    object: Literal["model"] = "model"
    owned_by: str = "prompt-puzzle"


class ModelList(BaseModel):
    object: Literal["list"] = "list"
    data: list[ModelCard]


def new_completion_id() -> str:
    return f"chatcmpl-{uuid4().hex}"
