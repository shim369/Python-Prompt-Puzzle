"""One provider for every upstream that speaks the OpenAI Chat Completions API."""

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable
from typing import Any, Literal, cast

import httpx2
import openai
import structlog
from openai import AsyncOpenAI, omit
from openai.types.chat import ChatCompletionMessageParam
from pydantic import SecretStr

from prompt_puzzle.providers.base import (
    ChatChunk,
    ChatRequest,
    ChatResult,
    FinishReason,
    UpstreamRejectedError,
    UpstreamUnavailableError,
    Usage,
    estimate_usage,
)

logger = structlog.stdlib.get_logger(__name__)

ReasoningEffort = Literal["none", "minimal", "low", "medium", "high"]

_FINISH_REASONS: dict[str, FinishReason] = {
    "stop": "stop",
    "length": "length",
    "content_filter": "content_filter",
}


def _finish_reason(value: str | None) -> FinishReason:
    return _FINISH_REASONS.get(value or "stop", "stop")


def _usage(usage: Any) -> Usage | None:  # noqa: ANN401 - SDK usage types differ per call
    if usage is None:
        return None
    return Usage(
        prompt_tokens=usage.prompt_tokens or 0,
        completion_tokens=usage.completion_tokens or 0,
        total_tokens=usage.total_tokens or 0,
    )


class OpenAICompatibleProvider:
    """Gemini API and Ollama differ only in name, base URL, API key and reasoning setting.

    Retries once on 5xx, timeouts and connection errors. A 429 is not retried: on a free tier
    it usually means the quota is gone, and waiting would only delay demo mode.
    """

    def __init__(
        self,
        name: str,
        base_url: str,
        api_key: SecretStr | None = None,
        *,
        timeout_seconds: float = 20.0,
        reasoning_effort: ReasoningEffort | None = None,
        retry_delay_seconds: float = 0.5,
        http_client: httpx2.AsyncClient | None = None,
    ) -> None:
        self._name = name
        self._reasoning_effort = reasoning_effort
        self._retry_delay_seconds = retry_delay_seconds
        self._client = AsyncOpenAI(
            # Ollama ignores the key, but the SDK requires one.
            api_key=api_key.get_secret_value() if api_key else "not-needed",
            base_url=base_url,
            timeout=timeout_seconds,
            max_retries=0,
            http_client=http_client,
        )

    @property
    def name(self) -> str:
        return self._name

    async def complete(self, request: ChatRequest) -> ChatResult:
        response = await self._with_retry(
            lambda: self._client.chat.completions.create(**self._params(request), stream=False)
        )
        choice = response.choices[0] if response.choices else None
        return ChatResult(
            content=(choice.message.content if choice else None) or "",
            model=response.model or request.model,
            provider=self._name,
            # No choice at all means the upstream withheld the answer.
            finish_reason=_finish_reason(choice.finish_reason) if choice else "content_filter",
            usage=_usage(response.usage) or estimate_usage(request),
        )

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatChunk]:
        chunks = await self._with_retry(
            lambda: self._client.chat.completions.create(
                **self._params(request), stream=True, stream_options={"include_usage": True}
            )
        )
        try:
            async for chunk in chunks:
                usage = _usage(chunk.usage)
                model = chunk.model or request.model
                for choice in chunk.choices:
                    yield ChatChunk(
                        provider=self._name,
                        model=model,
                        content=choice.delta.content or "",
                        finish_reason=(
                            _finish_reason(choice.finish_reason) if choice.finish_reason else None
                        ),
                    )
                if usage is not None:
                    yield ChatChunk(provider=self._name, model=model, usage=usage)
        except openai.APIError as error:
            raise UpstreamUnavailableError(f"stream_{type(error).__name__}") from None
        finally:
            await chunks.close()

    async def aclose(self) -> None:
        await self._client.close()

    def _params(self, request: ChatRequest) -> dict[str, Any]:
        messages = [{"role": m.role, "content": m.content} for m in request.messages]
        response_format = (
            request.response_format.model_dump(by_alias=True, exclude_none=True)
            if request.response_format
            else omit
        )
        return {
            "model": request.model,
            "messages": cast("list[ChatCompletionMessageParam]", messages),
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
            "response_format": response_format,
            "reasoning_effort": self._reasoning_effort or omit,
        }

    async def _with_retry[T](self, call: Callable[[], Awaitable[T]]) -> T:
        for attempt in (1, 2):
            try:
                return await call()
            except openai.RateLimitError:
                raise UpstreamUnavailableError("rate_limited") from None
            except (openai.InternalServerError, openai.APIConnectionError) as error:
                # APITimeoutError is a subclass of APIConnectionError.
                reason = type(error).__name__
                if attempt == 2:
                    raise UpstreamUnavailableError(reason) from None
                logger.warning("upstream_retry", upstream=self._name, reason=reason)
                await asyncio.sleep(self._retry_delay_seconds)
            except openai.APIStatusError as error:
                raise UpstreamRejectedError(error.status_code) from None
        raise AssertionError("unreachable")
