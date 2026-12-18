"""Turns a standard PostgreSQL connection string into asyncpg settings.

Neon hands out libpq-style URLs (`postgresql://...?sslmode=require&channel_binding=require`),
but asyncpg rejects those query parameters when they arrive through SQLAlchemy.
"""

import ssl
from dataclasses import dataclass

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_TLS_MODES = frozenset({"require", "verify-ca", "verify-full"})


@dataclass(frozen=True)
class DatabaseTarget:
    url: URL
    ssl: ssl.SSLContext | bool


def parse_database_url(value: str) -> DatabaseTarget:
    """Accept the same string that psql does.

    TLS is on unless the host is loopback or the URL says `sslmode=disable`. Whenever it is
    on, the certificate and host name are verified, which is stricter than libpq's `require`.
    """
    try:
        url = make_url(value)
    except ArgumentError:
        # The original message contains the URL, and with it the password.
        raise ValueError("is not a valid database URL") from None
    if url.drivername not in {"postgresql", "postgres", "postgresql+asyncpg"}:
        raise ValueError("must be a postgresql:// URL")
    if not url.host or not url.database:
        raise ValueError("must include a host and a database name")

    mode = url.query.get("sslmode", "disable" if url.host in _LOOPBACK_HOSTS else "require")
    if mode != "disable" and mode not in _TLS_MODES:
        raise ValueError("sslmode must be disable, require, verify-ca or verify-full")

    return DatabaseTarget(
        url=url.set(drivername="postgresql+asyncpg").difference_update_query(
            ["sslmode", "channel_binding"]
        ),
        ssl=mode != "disable" and ssl.create_default_context(),
    )
