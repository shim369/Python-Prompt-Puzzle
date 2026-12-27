"""Async engine construction."""

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from prompt_puzzle.config import Settings
from prompt_puzzle.db.url import parse_database_url


def create_engine(settings: Settings) -> AsyncEngine:
    """Create the engine. No connection is opened until first use."""
    target = parse_database_url(settings.database_url.get_secret_value())
    return create_async_engine(
        target.url,
        # Neon drops connections when it scales to zero, after five idle minutes. Replacing
        # them before that costs far fewer round trips than a ping before every use.
        pool_recycle=240,
        # Connections beyond pool_size would be closed after each use and opened again.
        pool_size=15,
        max_overflow=0,
        # Bound values (prompts, key hashes) must not appear in error messages or logs.
        hide_parameters=True,
        connect_args={"timeout": settings.database_timeout_seconds, "ssl": target.ssl},
    )


def autocommit(engine: AsyncEngine) -> AsyncEngine:
    """The same pool, for single statements that need no transaction.

    Skipping BEGIN and COMMIT leaves one round trip instead of three, which matters when the
    database is in another region (docs/adr/0020).
    """
    return engine.execution_options(isolation_level="AUTOCOMMIT")
