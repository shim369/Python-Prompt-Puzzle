"""The request pipeline shared by the HTTP API and, from phase 3, the game.

Order: route the model → per-key and per-tenant rate limits → tenant daily token quota →
provider (which applies the upstream quota and demo mode) → audit log.
"""

from collections.abc import AsyncGenerator

import anyio
from sqlalchemy.ext.asyncio import AsyncEngine

from prompt_puzzle.clock import Clock
from prompt_puzzle.gateway.audit import AuditEntry, AuditWriter
from prompt_puzzle.gateway.errors import GatewayError
from prompt_puzzle.gateway.keys import Principal
from prompt_puzzle.gateway.limits import (
    Limit,
    day_start,
    minute_start,
    seconds_until_next_minute,
    tokens_used_since,
    try_hit_all,
)
from prompt_puzzle.gateway.routing import ModelRouter, Route
from prompt_puzzle.providers import (
    ChatChunk,
    ChatRequest,
    ChatResult,
    UpstreamRejectedError,
    UpstreamUnavailableError,
)
from prompt_puzzle.providers.base import estimate_usage


class GatewayService:
    def __init__(
        self, engine: AsyncEngine, router: ModelRouter, audit: AuditWriter, clock: Clock
    ) -> None:
        self._engine = engine
        self._router = router
        self._audit = audit
        self._clock = clock

    def models(self) -> list[str]:
        return self._router.models()

    async def complete(self, principal: Principal, request: ChatRequest) -> ChatResult:
        entry = AuditEntry(principal, request, self._clock(), streamed=False)
        try:
            route = await self._admit(entry)
            upstream_request = request.model_copy(update={"model": route.upstream_model})
            try:
                result = await route.provider.complete(upstream_request)
            except (UpstreamRejectedError, UpstreamUnavailableError) as error:
                raise _upstream_error(entry, error) from None
            entry.status, entry.provider, entry.upstream_model = "ok", result.provider, result.model
            entry.usage = result.usage
            entry.completion.append(result.content)
            return result
        finally:
            await self._audit.write(entry, self._clock())

    async def stream(self, principal: Principal, request: ChatRequest) -> AsyncGenerator[ChatChunk]:
        """Returns once the first chunk has arrived, so that every failure up to that point
        becomes an HTTP error (or demo mode) instead of a broken stream."""
        entry = AuditEntry(principal, request, self._clock(), streamed=True)
        try:
            route = await self._admit(entry)
            upstream_request = request.model_copy(update={"model": route.upstream_model})
            chunks = route.provider.stream(upstream_request)
            try:
                first = await anext(chunks)
            except (UpstreamRejectedError, UpstreamUnavailableError) as error:
                raise _upstream_error(entry, error) from None
        except BaseException:
            await self._audit.write(entry, self._clock())
            raise
        return self._relay(entry, first, chunks)

    async def _relay(
        self, entry: AuditEntry, first: ChatChunk, chunks: AsyncGenerator[ChatChunk]
    ) -> AsyncGenerator[ChatChunk]:
        entry.provider, entry.upstream_model, entry.status = first.provider, first.model, "ok"
        try:
            chunk: ChatChunk | None = first
            while chunk is not None:
                entry.completion.append(chunk.content)
                entry.usage = chunk.usage or entry.usage
                yield chunk
                chunk = await anext(chunks, None)
        except UpstreamUnavailableError:
            entry.status = "upstream_interrupted"
            raise
        except BaseException:
            entry.status = "client_disconnected"
            raise
        finally:
            await chunks.aclose()
            entry.usage = entry.usage or estimate_usage(entry.request)
            # Shielded: a client disconnect cancels this task, but the usage must be recorded.
            with anyio.CancelScope(shield=True):
                await self._audit.write(entry, self._clock())

    async def _admit(self, entry: AuditEntry) -> Route:
        principal, now = entry.principal, entry.started_at
        route = self._router.resolve(entry.request.model)
        if route is None:
            entry.status = "model_not_found"
            raise GatewayError(
                404,
                "invalid_request_error",
                "model_not_found",
                f"model {entry.request.model!r} does not exist; see GET /v1/models",
            )
        window = minute_start(now)
        limits = [
            Limit(f"key:{principal.api_key_id}", window, principal.key_requests_per_minute),
            Limit(f"tenant:{principal.tenant_id}", window, principal.tenant_requests_per_minute),
        ]
        if not await try_hit_all(self._engine, limits):
            entry.status = "rate_limited"
            raise GatewayError(
                429,
                "rate_limit_error",
                "rate_limit_exceeded",
                "too many requests for this API key or tenant; retry later",
                headers={"Retry-After": str(seconds_until_next_minute(now))},
            )
        used = await tokens_used_since(self._engine, day_start(now), tenant_id=principal.tenant_id)
        if used >= principal.tenant_tokens_per_day:
            entry.status = "quota_exceeded"
            raise GatewayError(
                429,
                "rate_limit_error",
                "daily_quota_exceeded",
                "the daily token quota for this tenant is used up; it resets at midnight "
                "Pacific time",
            )
        return route


def _upstream_error(
    entry: AuditEntry, error: UpstreamRejectedError | UpstreamUnavailableError
) -> GatewayError:
    entry.status = "upstream_error"
    if isinstance(error, UpstreamRejectedError):
        return GatewayError(
            502, "api_error", "upstream_rejected", "the upstream model rejected the request"
        )
    return GatewayError(503, "api_error", "upstream_unavailable", "the upstream is unavailable")
