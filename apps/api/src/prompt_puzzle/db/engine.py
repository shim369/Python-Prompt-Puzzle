"""Async engine construction."""

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from prompt_puzzle.config import Settings
from prompt_puzzle.db.url import parse_database_url


def create_engine(settings: Settings) -> AsyncEngine:
    """Create the engine. No connection is opened until first use."""
    target = parse_database_url(settings.database_url.get_secret_value())
    return create_async_engine(
        target.url,
        # Neon drops connections when it scales to zero; pre-ping replaces dead ones.
        pool_pre_ping=True,
        # Bound values (prompts, key hashes) must not appear in error messages or logs.
        hide_parameters=True,
        connect_args={"timeout": settings.database_timeout_seconds, "ssl": target.ssl},
    )
