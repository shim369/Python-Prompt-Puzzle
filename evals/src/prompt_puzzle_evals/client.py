"""Calls the gateway over HTTP, exactly as any tenant would, and times every call."""

import asyncio
import time
from dataclasses import dataclass, field
from typing import Literal

import httpx2
from openai import APIConnectionError, APIStatusError, AsyncOpenAI, RateLimitError, omit
from openai.types.chat import ChatCompletion

from prompt_puzzle.providers import ChatRequest, ChatResult, Usage

_FINISH = {"stop": "stop", "length": "length", "content_filter": "content_filter"}
MAX_RATE_LIMIT_RETRIES = 3
MAX_RETRY_AFTER_SECONDS = 60.0


class EvalCallError(Exception):
    """A call failed for a reason other than demo mode. Never includes response bodies."""


@dataclass(frozen=True)
class CallRecord:
    kind: Literal["generation", "judge"]
    model: str
    provider: str
    latency_ms: float
    prompt_tokens: int
    completion_tokens: int


@dataclass
class GatewayClient:
    """Paced, timed access to the gateway's chat completions."""

    base_url: str
    api_key: str
    requests_per_minute: float = 0  # 0: no pacing
    timeout_seconds: float = 60
    http_client: httpx2.AsyncClient | None = None
    records: list[CallRecord] = field(default_factory=list)
    _next_call_at: float = 0.0

    def __post_init__(self) -> None:
        self._client = AsyncOpenAI(
            base_url=self.base_url,
            api_key=self.api_key,
            max_retries=0,
            timeout=self.timeout_seconds,
            http_client=self.http_client,
        )

    async def aclose(self) -> None:
        await self._client.close()

    async def complete(self, request: ChatRequest) -> ChatResult:
        for retry in range(MAX_RATE_LIMIT_RETRIES + 1):
            await self._pace()
            started = time.perf_counter()
            try:
                raw = await self._client.chat.completions.with_raw_response.create(
                    model=request.model,
                    messages=[m.model_dump() for m in request.messages],  # type: ignore[misc]
                    temperature=request.temperature,
                    max_tokens=request.max_tokens,
                    response_format=(
                        request.response_format.model_dump(by_alias=True, exclude_none=True)  # type: ignore[arg-type]
                        if request.response_format
                        else omit
                    ),
                )
            except RateLimitError as error:
                if retry == MAX_RATE_LIMIT_RETRIES:
                    raise EvalCallError("rate limited") from None
                await asyncio.sleep(_retry_after(error.response.headers))
                continue
            except APIStatusError as error:
                raise EvalCallError(f"gateway returned {error.status_code}") from None
            except APIConnectionError:
                raise EvalCallError("gateway unreachable") from None
            latency_ms = (time.perf_counter() - started) * 1000
            return self._result(request, raw.parse(), raw.headers.get("x-pp-provider"), latency_ms)
        raise AssertionError("unreachable")  # pragma: no cover

    def _result(
        self,
        request: ChatRequest,
        completion: ChatCompletion,
        provider: str | None,
        latency_ms: float,
    ) -> ChatResult:
        choice = completion.choices[0] if completion.choices else None
        usage = completion.usage
        result = ChatResult(
            content=(choice.message.content or "") if choice else "",
            model=completion.model,
            provider=provider or "unknown",
            finish_reason=_FINISH.get(choice.finish_reason if choice else "", "stop"),
            usage=Usage(
                prompt_tokens=usage.prompt_tokens if usage else 0,
                completion_tokens=usage.completion_tokens if usage else 0,
            ),
        )
        self.records.append(
            CallRecord(
                kind="judge" if request.response_format is not None else "generation",
                model=request.model,
                provider=result.provider,
                latency_ms=latency_ms,
                prompt_tokens=result.usage.prompt_tokens,
                completion_tokens=result.usage.completion_tokens,
            )
        )
        return result

    async def _pace(self) -> None:
        if self.requests_per_minute <= 0:
            return
        now = time.monotonic()
        wait = self._next_call_at - now
        if wait > 0:
            await asyncio.sleep(wait)
        self._next_call_at = max(now, self._next_call_at) + 60 / self.requests_per_minute


def _retry_after(headers: httpx2.Headers) -> float:
    try:
        seconds = float(headers.get("retry-after", "5"))
    except ValueError:
        seconds = 5.0
    return min(max(seconds, 0.0), MAX_RETRY_AFTER_SECONDS)
