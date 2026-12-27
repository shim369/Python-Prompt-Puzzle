"""Deletes records past their retention period (docs/adr/0019). Run daily by `purge`."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import Delete, delete, exists, func, select
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from prompt_puzzle.db.models import AuditLog, Player, RateCounter, Submission

# Usage reports look back 30 days, and player sessions last as long.
RETENTION = timedelta(days=30)
# A margin, so that no player with a valid session is ever deleted.
PLAYER_RETENTION = RETENTION + timedelta(days=1)


@dataclass(frozen=True)
class PurgeReport:
    submissions: int
    audit_logs: int
    rate_counters: int
    players: int
    database_bytes: int


async def purge(engine: AsyncEngine, now: datetime) -> PurgeReport:
    """Passed submissions stay, because the rankings are made of them."""
    cutoff = now - RETENTION
    async with engine.begin() as connection:
        submissions = await _run(
            connection,
            delete(Submission).where(Submission.created_at < cutoff, Submission.status != "passed"),
        )
        audit_logs = await _run(connection, delete(AuditLog).where(AuditLog.created_at < cutoff))
        counters = await _run(
            connection, delete(RateCounter).where(RateCounter.window_start < cutoff)
        )
        # Hidden players have records, or nothing left to hide.
        players = await _run(
            connection,
            delete(Player).where(
                Player.created_at < now - PLAYER_RETENTION,
                ~exists().where(Submission.player_id == Player.id),
            ),
        )
        size = await connection.scalar(select(func.pg_database_size(func.current_database())))
    return PurgeReport(submissions, audit_logs, counters, players, int(size or 0))


async def _run(connection: AsyncConnection, statement: Delete) -> int:
    return (await connection.execute(statement)).rowcount
