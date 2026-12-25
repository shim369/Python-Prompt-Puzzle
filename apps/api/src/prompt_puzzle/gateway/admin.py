"""Tenant and API key management, shared by the CLI and the admin API."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from prompt_puzzle.db.models import ApiKey, Tenant
from prompt_puzzle.gateway.keys import DISPLAY_PREFIX_LENGTH, generate_api_key, hash_api_key


class AdminError(Exception):
    pass


@dataclass(frozen=True)
class IssuedKey:
    key: str
    prefix: str
    expires_at: datetime | None


async def create_tenant(
    engine: AsyncEngine, name: str, *, requests_per_minute: int, tokens_per_day: int
) -> None:
    async with async_sessionmaker(engine).begin() as session:
        if await session.scalar(select(Tenant.id).where(Tenant.name == name)):
            raise AdminError(f"tenant {name!r} already exists")
        session.add(
            Tenant(
                name=name, requests_per_minute=requests_per_minute, tokens_per_day=tokens_per_day
            )
        )


async def set_tenant_active(engine: AsyncEngine, name: str, *, active: bool) -> None:
    async with engine.begin() as connection:
        result = await connection.execute(
            update(Tenant).where(Tenant.name == name).values(is_active=active)
        )
    if result.rowcount == 0:
        raise AdminError(f"tenant {name!r} not found")


async def issue_api_key(
    engine: AsyncEngine,
    tenant_name: str,
    *,
    name: str,
    requests_per_minute: int,
    expires_in: timedelta | None,
    now: datetime,
    is_admin: bool = False,
) -> IssuedKey:
    key = generate_api_key()
    expires_at = now + expires_in if expires_in else None
    async with async_sessionmaker(engine).begin() as session:
        tenant_id = await session.scalar(select(Tenant.id).where(Tenant.name == tenant_name))
        if tenant_id is None:
            raise AdminError(f"tenant {tenant_name!r} not found")
        session.add(
            ApiKey(
                tenant_id=tenant_id,
                name=name,
                prefix=key[:DISPLAY_PREFIX_LENGTH],
                key_hash=hash_api_key(key),
                requests_per_minute=requests_per_minute,
                expires_at=expires_at,
                is_admin=is_admin,
            )
        )
    return IssuedKey(key=key, prefix=key[:DISPLAY_PREFIX_LENGTH], expires_at=expires_at)


async def revoke_api_key(engine: AsyncEngine, prefix: str, *, now: datetime) -> None:
    async with engine.begin() as connection:
        matches = await connection.scalar(
            select(func.count()).select_from(ApiKey).where(ApiKey.prefix == prefix)
        )
        if matches != 1:
            raise AdminError(f"{matches} keys match prefix {prefix!r}; expected exactly 1")
        await connection.execute(
            update(ApiKey)
            .where(ApiKey.prefix == prefix, ApiKey.revoked_at.is_(None))
            .values(revoked_at=now)
        )


@dataclass(frozen=True)
class KeySummary:
    prefix: str
    tenant: str
    name: str
    created_at: datetime
    expires_at: datetime | None
    revoked_at: datetime | None
    is_admin: bool


async def list_api_keys(engine: AsyncEngine) -> list[KeySummary]:
    statement = (
        select(
            ApiKey.prefix,
            Tenant.name,
            ApiKey.name,
            ApiKey.created_at,
            ApiKey.expires_at,
            ApiKey.revoked_at,
            ApiKey.is_admin,
        )
        .join(Tenant, Tenant.id == ApiKey.tenant_id)
        .order_by(ApiKey.created_at)
    )
    async with engine.connect() as connection:
        return [KeySummary(*row) for row in await connection.execute(statement)]
