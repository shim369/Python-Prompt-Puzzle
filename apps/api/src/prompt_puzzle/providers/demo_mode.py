"""Keeps upstream calls inside the free tier by switching to demo mode."""

from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import Protocol

import structlog

from prompt_puzzle.providers.base import (
    ChatChunk,
    ChatRequest,
    ChatResult,
    LLMProvider,
    UpstreamUnavailableError,
)

logger = structlog.stdlib.get_logger(__name__)


class UpstreamQuota(Protocol):
    """Gateway-wide limits for one upstream, shared by every tenant and replica."""

    async def try_acquire(self) -> bool:
        """Reserve one upstream request. False when a limit has been reached."""
        ...


class UnlimitedQuota:
    """For upstreams without a free tier to protect, such as a local Ollama."""

    async def try_acquire(self) -> bool:
        return True


class QuotaGuardedProvider:
    """Calls the upstream while quota remains and it is healthy; the demo provider otherwise.

    Every provider that reaches an external API must be wrapped in this class. Demo mode
    starts when the quota is used up, or when the upstream is rate limited, failing or
    unreachable. `provider` on each result and chunk tells callers which one answered.
    """

    def __init__(self, upstream: LLMProvider, demo: LLMProvider, quota: UpstreamQuota) -> None:
        self._upstream = upstream
        self._demo = demo
        self._quota = quota

    @property
    def name(self) -> str:
        return self._upstream.name

    async def complete(self, request: ChatRequest) -> ChatResult:
        if not await self._quota.try_acquire():
            self._log_demo_mode("upstream_quota_reached")
            return await self._demo.complete(request)
        try:
            return await self._upstream.complete(request)
        except UpstreamUnavailableError as error:
            self._log_demo_mode(error.reason)
            return await self._demo.complete(request)

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatChunk]:
        if not await self._quota.try_acquire():
            self._log_demo_mode("upstream_quota_reached")
            async with aclosing(self._demo.stream(request)) as chunks:
                async for chunk in chunks:
                    yield chunk
            return

        async with aclosing(self._upstream.stream(request)) as chunks:
            try:
                first = await anext(chunks)
            except StopAsyncIteration:
                return
            except UpstreamUnavailableError as error:
                # Nothing has been sent yet, so the demo provider can still answer in full.
                self._log_demo_mode(error.reason)
                async with aclosing(self._demo.stream(request)) as demo_chunks:
                    async for chunk in demo_chunks:
                        yield chunk
                return
            yield first
            async for chunk in chunks:
                yield chunk

    async def aclose(self) -> None:
        await self._upstream.aclose()

    def _log_demo_mode(self, reason: str) -> None:
        logger.warning("demo_mode", upstream=self._upstream.name, reason=reason)
