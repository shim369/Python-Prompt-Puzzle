"""ORM models."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid7

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    # Explicit constraint names let later migrations alter or drop them reliably.
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    is_active: Mapped[bool] = mapped_column(server_default=true())
    requests_per_minute: Mapped[int] = mapped_column(server_default="60")
    tokens_per_day: Mapped[int] = mapped_column(server_default="100000")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ApiKey(Base):
    """Only the SHA-256 of the key is stored; the key itself is shown once when issued."""

    __tablename__ = "api_keys"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    # The first characters, so that a key can be identified without revealing it.
    prefix: Mapped[str] = mapped_column(String(16), index=True)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    requests_per_minute: Mapped[int] = mapped_column(server_default="30")
    # Admin keys may also call the admin API. They are issued only from the CLI.
    is_admin: Mapped[bool] = mapped_column(server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RateCounter(Base):
    """Requests counted per scope (a tenant, a key or an upstream) and fixed time window."""

    __tablename__ = "rate_counters"

    scope: Mapped[str] = mapped_column(String(100), primary_key=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    hits: Mapped[int] = mapped_column(Integer)


class AuditLog(Base):
    """One row per authenticated gateway request. Also the source of daily token totals."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_tenant_id_created_at", "tenant_id", "created_at"),
        Index("ix_audit_logs_provider_created_at", "provider", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    request_id: Mapped[str | None] = mapped_column(String(64))
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"))
    api_key_id: Mapped[UUID] = mapped_column(ForeignKey("api_keys.id"))
    model: Mapped[str] = mapped_column(String(100))
    # Null when the request was rejected before reaching any provider.
    provider: Mapped[str | None] = mapped_column(String(32))
    upstream_model: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(32))
    streamed: Mapped[bool] = mapped_column(server_default=false())
    prompt_tokens: Mapped[int] = mapped_column(server_default="0")
    completion_tokens: Mapped[int] = mapped_column(server_default="0")
    total_tokens: Mapped[int] = mapped_column(server_default="0")
    usage_estimated: Mapped[bool] = mapped_column(server_default=false())
    latency_ms: Mapped[int] = mapped_column(server_default="0")
    # Stored only when PP_AUDIT_STORE_CONTENT is true.
    prompt_content: Mapped[str | None] = mapped_column(Text)
    completion_content: Mapped[str | None] = mapped_column(Text)


class Player(Base):
    """An anonymous player, identified by a signed cookie."""

    __tablename__ = "players"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    nickname: Mapped[str] = mapped_column(String(20))
    # When the player accepted the terms (Gemini data use, 18 or older).
    consented_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Set by an operator to keep the player's records out of rankings.
    is_hidden: Mapped[bool] = mapped_column(server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Puzzle(Base):
    __tablename__ = "puzzles"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    slug: Mapped[str] = mapped_column(String(50), unique=True)
    difficulty: Mapped[int]
    sort_order: Mapped[int]
    published: Mapped[bool]
    input_text: Mapped[str] = mapped_column(Text)
    max_tokens: Mapped[int]
    runs: Mapped[int]
    llm_judged: Mapped[bool]
    rule: Mapped[dict[str, Any]] = mapped_column(JSONB)
    reference_answers: Mapped[list[str]] = mapped_column(JSONB)
    texts: Mapped[dict[str, Any]] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PromptVersion(Base):
    """Versioned prompts per puzzle, `system` or `judge`. Rows are never changed.

    The highest version is the one in use; restoring an old version adds a copy of it. An
    empty `system` body means no system message.
    """

    __tablename__ = "prompt_versions"
    __table_args__ = (UniqueConstraint("puzzle_id", "kind", "version"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    puzzle_id: Mapped[UUID] = mapped_column(ForeignKey("puzzles.id"))
    kind: Mapped[str] = mapped_column(String(20))
    version: Mapped[int]
    body: Mapped[str] = mapped_column(Text)
    # The operator who made the version; null for puzzles.toml and older rows.
    created_by: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Submission(Base):
    __tablename__ = "submissions"
    __table_args__ = (
        Index("ix_submissions_ranking", "puzzle_id", "status", "prompt_tokens", "created_at"),
        Index("ix_submissions_player_id_created_at", "player_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    player_id: Mapped[UUID] = mapped_column(ForeignKey("players.id"))
    puzzle_id: Mapped[UUID] = mapped_column(ForeignKey("puzzles.id"))
    attempt: Mapped[int]
    # passed, failed, disqualified or demo. Only `passed` is ranked.
    status: Mapped[str] = mapped_column(String(20))
    reason_code: Mapped[str] = mapped_column(String(40))
    reason: Mapped[str] = mapped_column(String(300))
    # The score: the prompt's length in o200k_base tokens.
    prompt_tokens: Mapped[int]
    # Kept only for passed submissions, which the ranking needs; others are discarded.
    prompt: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(String(100))
    judge_version: Mapped[int | None]
    system_version: Mapped[int | None]
    # Everything the submission cost upstream, judge calls included.
    llm_tokens: Mapped[int] = mapped_column(server_default="0")


class AdminAuditLog(Base):
    """One row per change made through the admin API: who, when, what. No secrets."""

    __tablename__ = "admin_audit_logs"
    __table_args__ = (Index("ix_admin_audit_logs_created_at", "created_at"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    api_key_id: Mapped[UUID] = mapped_column(ForeignKey("api_keys.id"))
    # The signed-in operator, as passed on by the admin console.
    operator: Mapped[str] = mapped_column(String(100))
    action: Mapped[str] = mapped_column(String(50))
    target: Mapped[str] = mapped_column(String(100))
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
