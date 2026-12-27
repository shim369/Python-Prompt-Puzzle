"""Rate limits and quotas, kept in PostgreSQL so that every replica shares them.

Counters use fixed windows and one atomic upsert per scope, so concurrent requests can never
exceed a limit. Daily windows start at midnight Pacific time, the reset time of Gemini's
free tier; tenant quotas use the same day so that there is only one "day" to reason about.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from prompt_puzzle.clock import Clock
from prompt_puzzle.db.engine import autocommit
from prompt_puzzle.db.models import AuditLog, RateCounter

QUOTA_TIMEZONE = ZoneInfo("America/Los_Angeles")


def minute_start(now: datetime) -> datetime:
    return now.replace(second=0, microsecond=0)


def day_start(now: datetime) -> datetime:
    local = now.astimezone(QUOTA_TIMEZONE)
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


def seconds_until_next_minute(now: datetime) -> int:
    return max(1, int((minute_start(now) + timedelta(minutes=1) - now).total_seconds()) + 1)


@dataclass(frozen=True)
class Limit:
    scope: str
    window_start: datetime
    max_hits: int


class _LimitReachedError(Exception):
    pass


async def _hit(connection: AsyncConnection, limit: Limit) -> None:
    if limit.max_hits <= 0:
        raise _LimitReachedError
    statement = (
        insert(RateCounter)
        .values(scope=limit.scope, window_start=limit.window_start, hits=1)
        .on_conflict_do_update(
            index_elements=[RateCounter.scope, RateCounter.window_start],
            set_={"hits": RateCounter.hits + 1},
            where=RateCounter.hits < limit.max_hits,
        )
        .returning(RateCounter.hits)
    )
    if (await connection.execute(statement)).first() is None:
        raise _LimitReachedError


async def try_hit_all(engine: AsyncEngine, limits: Sequence[Limit]) -> bool:
    """Count one request against every limit, or against none if any is already full."""
    try:
        async with engine.begin() as connection:
            for limit in limits:
                await _hit(connection, limit)
    except _LimitReachedError:
        return False  # leaving the block rolled back the hits already made
    return True


async def tokens_used_since(
    engine: AsyncEngine,
    since: datetime,
    *,
    tenant_id: UUID | None = None,
    provider: str | None = None,
) -> int:
    statement = select(func.coalesce(func.sum(AuditLog.total_tokens), 0)).where(
        AuditLog.created_at >= since
    )
    if tenant_id is not None:
        statement = statement.where(AuditLog.tenant_id == tenant_id)
    if provider is not None:
        statement = statement.where(AuditLog.provider == provider)
    async with autocommit(engine).connect() as connection:
        return int((await connection.execute(statement)).scalar_one())


@dataclass(frozen=True)
class UpstreamLimits:
    """Set below the provider's own limits, so that demo mode starts before errors do."""

    requests_per_minute: int
    requests_per_day: int
    tokens_per_day: int


class DatabaseUpstreamQuota:
    """UpstreamQuota shared through PostgreSQL by all tenants and replicas."""

    def __init__(
        self, engine: AsyncEngine, provider: str, limits: UpstreamLimits, clock: Clock
    ) -> None:
        self._engine = engine
        self._provider = provider
        self._limits = limits
        self._clock = clock

    async def try_acquire(self) -> bool:
        now = self._clock()
        today = day_start(now)
        used = await tokens_used_since(self._engine, today, provider=self._provider)
        if used >= self._limits.tokens_per_day:
            return False
        return await try_hit_all(
            self._engine,
            [
                Limit(
                    f"upstream:{self._provider}:minute",
                    minute_start(now),
                    self._limits.requests_per_minute,
                ),
                Limit(f"upstream:{self._provider}:day", today, self._limits.requests_per_day),
            ],
        )
