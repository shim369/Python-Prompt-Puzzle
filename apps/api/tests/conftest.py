"""Shared fixtures."""

import asyncio
import os
from collections.abc import Iterator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from prompt_puzzle.config import Settings
from prompt_puzzle.db.url import parse_database_url
from prompt_puzzle.main import create_app

# Port 1 is never listening, so connections fail immediately.
UNREACHABLE_DATABASE_URL = "postgresql://user:dummy-pw@127.0.0.1:1/none"


@pytest.fixture(autouse=True)
def _isolated_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the developer's .env and PP_* variables from affecting tests."""
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    for name in list(os.environ):
        if name.startswith("PP_") and name != "PP_TEST_DATABASE_URL":
            monkeypatch.delenv(name)


@pytest.fixture
def settings() -> Settings:
    return Settings(database_url=UNREACHABLE_DATABASE_URL)


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as test_client:
        yield test_client


async def _execute(url: str, statement: str) -> None:
    engine = create_async_engine(parse_database_url(url).url, isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            await connection.execute(text(statement))
    finally:
        await engine.dispose()


@pytest.fixture
def database_url() -> Iterator[str]:
    """A temporary, empty database, so tests never touch development data."""
    server_url = os.environ.get("PP_TEST_DATABASE_URL")
    if not server_url:
        pytest.skip("PP_TEST_DATABASE_URL is not set")
    name = f"pp_test_{uuid4().hex}"
    asyncio.run(_execute(server_url, f'CREATE DATABASE "{name}"'))
    try:
        yield make_url(server_url).set(database=name).render_as_string(hide_password=False)
    finally:
        asyncio.run(_execute(server_url, f'DROP DATABASE "{name}" WITH (FORCE)'))
