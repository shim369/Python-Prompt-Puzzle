import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from helpers import FakeClock
from prompt_puzzle.config import Settings
from prompt_puzzle.db.engine import create_engine
from prompt_puzzle.gateway.limits import (
    DatabaseUpstreamQuota,
    Limit,
    UpstreamLimits,
    day_start,
    seconds_until_next_minute,
    try_hit_all,
)

NOW = datetime(2026, 12, 23, 3, 0, 30, tzinfo=UTC)


def test_days_start_at_midnight_pacific_time() -> None:
    # 03:00 UTC on 23 Dec is 19:00 on 22 Dec in California (UTC-8).
    assert day_start(NOW) == datetime(2026, 12, 22, 8, 0, tzinfo=UTC)
    assert day_start(datetime(2026, 7, 1, 6, 59, tzinfo=UTC)) == datetime(
        2026, 6, 30, 7, 0, tzinfo=UTC
    )


def test_retry_after_points_into_the_next_window() -> None:
    assert seconds_until_next_minute(NOW) == 31


def _run[T](database_url: str, work: Callable[[AsyncEngine], Awaitable[T]]) -> T:
    async def run() -> T:
        engine = create_engine(Settings(database_url=database_url))
        try:
            return await work(engine)
        finally:
            await engine.dispose()

    return asyncio.run(run())


@pytest.mark.db
def test_concurrent_requests_never_exceed_the_limit(migrated_database_url: str) -> None:
    async def work(engine: AsyncEngine) -> list[bool]:
        limit = Limit("key:k", NOW, 5)
        return await asyncio.gather(*(try_hit_all(engine, [limit]) for _ in range(20)))

    assert sum(_run(migrated_database_url, work)) == 5


@pytest.mark.db
def test_a_full_limit_rolls_back_the_others(migrated_database_url: str) -> None:
    async def work(engine: AsyncEngine) -> list[bool]:
        key, tenant = Limit("key:a", NOW, 10), Limit("tenant:t", NOW, 1)
        return [
            await try_hit_all(engine, [key, tenant]),
            await try_hit_all(engine, [key, tenant]),  # tenant full: the key hit is undone
            await try_hit_all(engine, [Limit("key:a", NOW, 1)]),  # so the key has used only 1
        ]

    assert _run(migrated_database_url, work) == [True, False, False]


@pytest.mark.db
def test_windows_are_counted_separately(migrated_database_url: str) -> None:
    later = NOW.replace(minute=1)

    async def work(engine: AsyncEngine) -> list[bool]:
        return [
            await try_hit_all(engine, [Limit("s", NOW, 1)]),
            await try_hit_all(engine, [Limit("s", NOW, 1)]),
            await try_hit_all(engine, [Limit("s", later, 1)]),
            await try_hit_all(engine, [Limit("s", later, 0)]),
        ]

    assert _run(migrated_database_url, work) == [True, False, True, False]


@pytest.mark.db
def test_upstream_quota_enforces_per_minute_and_per_day(migrated_database_url: str) -> None:
    clock = FakeClock(NOW)

    async def work(engine: AsyncEngine) -> list[bool]:
        limits = UpstreamLimits(requests_per_minute=2, requests_per_day=3, tokens_per_day=10**6)
        quota = DatabaseUpstreamQuota(engine, "gemini", limits, clock)
        results = [await quota.try_acquire() for _ in range(3)]  # third: minute full
        clock.advance(minutes=1)
        results += [await quota.try_acquire() for _ in range(2)]  # fifth: day full
        clock.advance(days=1)
        results.append(await quota.try_acquire())
        return results

    assert _run(migrated_database_url, work) == [True, True, False, True, False, True]
