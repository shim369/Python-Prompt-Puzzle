import asyncio
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, inspect
from sqlalchemy.ext.asyncio import create_async_engine

from prompt_puzzle.db.url import parse_database_url

ALEMBIC_INI = Path(__file__).parents[1] / "alembic.ini"


async def _table_names(url: str) -> set[str]:
    def read(connection: Connection) -> set[str]:
        return set(inspect(connection).get_table_names())

    engine = create_async_engine(parse_database_url(url).url)
    try:
        async with engine.connect() as connection:
            return await connection.run_sync(read)
    finally:
        await engine.dispose()


@pytest.mark.db
def test_migrations_apply_match_models_and_revert(
    database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PP_DATABASE_URL", database_url)
    config = Config(ALEMBIC_INI)

    command.upgrade(config, "head")
    assert {
        "tenants",
        "api_keys",
        "rate_counters",
        "audit_logs",
        "players",
        "puzzles",
        "prompt_versions",
        "submissions",
    } <= asyncio.run(_table_names(database_url))
    command.check(config)  # fails if the models and migrations have drifted apart

    command.downgrade(config, "base")
    assert asyncio.run(_table_names(database_url)) <= {"alembic_version"}
