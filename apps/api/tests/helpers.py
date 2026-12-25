"""Helpers shared by the tests."""

import asyncio
import contextlib
from datetime import datetime, timedelta

from prompt_puzzle.clock import Clock
from prompt_puzzle.config import Settings
from prompt_puzzle.db.engine import create_engine
from prompt_puzzle.gateway import admin

# Port 1 is never listening, so connections fail immediately.
UNREACHABLE_DATABASE_URL = "postgresql://user:dummy-pw@127.0.0.1:1/none"


class FakeClock:
    """A clock that tests move by hand."""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


def make_tenant_key(
    database_url: str,
    clock: Clock,
    *,
    tenant: str = "acme",
    tenant_rpm: int = 60,
    key_rpm: int = 30,
    tokens_per_day: int = 100_000,
    expires_in: timedelta | None = timedelta(days=30),
    is_admin: bool = False,
) -> str:
    async def run() -> str:
        engine = create_engine(Settings(database_url=database_url))
        try:
            with contextlib.suppress(admin.AdminError):  # already created by an earlier call
                await admin.create_tenant(
                    engine, tenant, requests_per_minute=tenant_rpm, tokens_per_day=tokens_per_day
                )
            issued = await admin.issue_api_key(
                engine,
                tenant,
                name="test",
                requests_per_minute=key_rpm,
                expires_in=expires_in,
                now=clock(),
                is_admin=is_admin,
            )
            return issued.key
        finally:
            await engine.dispose()

    return asyncio.run(run())
