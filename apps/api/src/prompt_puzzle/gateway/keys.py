"""API key issuing, hashing and authentication."""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import Select, or_, select
from sqlalchemy.ext.asyncio import AsyncEngine

from prompt_puzzle.db.engine import autocommit
from prompt_puzzle.db.models import ApiKey, Tenant

KEY_PREFIX = "pp_"
DISPLAY_PREFIX_LENGTH = 12
MAX_KEY_LENGTH = 100


def generate_api_key() -> str:
    """256 bits of randomness, so a fast hash is enough and no salt is needed."""
    return KEY_PREFIX + secrets.token_urlsafe(32)


def hash_api_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


@dataclass(frozen=True)
class Principal:
    """The tenant and key behind an authenticated request, with their limits."""

    tenant_id: UUID
    api_key_id: UUID
    tenant_requests_per_minute: int
    key_requests_per_minute: int
    tenant_tokens_per_day: int


_PRINCIPAL = select(
    ApiKey.id,
    ApiKey.tenant_id,
    ApiKey.requests_per_minute,
    Tenant.requests_per_minute,
    Tenant.tokens_per_day,
).join(Tenant, Tenant.id == ApiKey.tenant_id)


async def _fetch_principal(
    engine: AsyncEngine, statement: Select[UUID, UUID, int, int, int]
) -> Principal | None:
    async with autocommit(engine).connect() as connection:
        row = (await connection.execute(statement)).first()
    if row is None:
        return None
    key_id, tenant_id, key_rpm, tenant_rpm, tenant_tokens = row
    return Principal(
        tenant_id=tenant_id,
        api_key_id=key_id,
        tenant_requests_per_minute=tenant_rpm,
        key_requests_per_minute=key_rpm,
        tenant_tokens_per_day=tenant_tokens,
    )


async def authenticate(engine: AsyncEngine, key: str, now: datetime) -> Principal | None:
    """None for unknown, revoked or expired keys and for disabled tenants alike."""
    if not key.startswith(KEY_PREFIX) or len(key) > MAX_KEY_LENGTH:
        return None
    statement = _PRINCIPAL.where(
        ApiKey.key_hash == hash_api_key(key),
        ApiKey.revoked_at.is_(None),
        or_(ApiKey.expires_at.is_(None), ApiKey.expires_at > now),
        Tenant.is_active.is_(True),
    )
    return await _fetch_principal(engine, statement)


async def load_principal(engine: AsyncEngine, tenant_name: str, key_name: str) -> Principal | None:
    """For in-process callers such as the game, which hold no key of their own."""
    statement = _PRINCIPAL.where(
        Tenant.name == tenant_name,
        ApiKey.name == key_name,
        ApiKey.revoked_at.is_(None),
        Tenant.is_active.is_(True),
    )
    return await _fetch_principal(engine, statement)
