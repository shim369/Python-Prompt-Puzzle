"""Keeps upstream calls inside the free tier by switching to demo mode."""

from typing import Protocol

import structlog

from prompt_puzzle.providers.base import ChatRequest, ChatResult, LLMProvider

logger = structlog.stdlib.get_logger(__name__)


class UpstreamQuota(Protocol):
    """Gateway-wide per-minute and per-day limits, shared by every tenant.

    Phase 2 implements this with atomic counters in PostgreSQL, so that all replicas
    share one budget.
    """

    async def try_acquire(self) -> bool:
        """Reserve one upstream request. False when a limit has been reached."""
        ...


class QuotaGuardedProvider:
    """Calls the upstream only while quota remains, and the demo provider otherwise.

    Every provider that reaches an external API must be wrapped in this class.
    `ChatResult.provider` tells callers which of the two answered.
    """

    def __init__(self, upstream: LLMProvider, demo: LLMProvider, quota: UpstreamQuota) -> None:
        self.name = upstream.name
        self._upstream = upstream
        self._demo = demo
        self._quota = quota

    async def complete(self, request: ChatRequest) -> ChatResult:
        if await self._quota.try_acquire():
            return await self._upstream.complete(request)
        logger.warning("demo_mode", reason="upstream_quota_reached", upstream=self.name)
        return await self._demo.complete(request)
