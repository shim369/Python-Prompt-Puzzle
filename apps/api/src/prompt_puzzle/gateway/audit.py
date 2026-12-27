"""Audit log writes. Prompt and completion text are stored only when explicitly enabled."""

import json
from dataclasses import dataclass, field
from datetime import datetime

import structlog
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from prompt_puzzle.db.engine import autocommit
from prompt_puzzle.db.models import AuditLog
from prompt_puzzle.gateway.keys import Principal
from prompt_puzzle.providers import ChatRequest, Usage

logger = structlog.stdlib.get_logger(__name__)


@dataclass
class AuditEntry:
    """Filled in while a request is handled, then written once."""

    principal: Principal
    request: ChatRequest
    started_at: datetime
    streamed: bool
    status: str = "error"
    provider: str | None = None
    upstream_model: str | None = None
    usage: Usage | None = None
    completion: list[str] = field(default_factory=list)


class AuditWriter:
    def __init__(self, engine: AsyncEngine, *, store_content: bool) -> None:
        self._engine = engine
        self._store_content = store_content

    async def write(self, entry: AuditEntry, finished_at: datetime) -> None:
        """Never raises: a failed audit write must not turn a served answer into an error."""
        usage = entry.usage or Usage(prompt_tokens=0, completion_tokens=0)
        row = AuditLog(
            created_at=entry.started_at,
            request_id=structlog.contextvars.get_contextvars().get("request_id"),
            tenant_id=entry.principal.tenant_id,
            api_key_id=entry.principal.api_key_id,
            model=entry.request.model,
            provider=entry.provider,
            upstream_model=entry.upstream_model,
            status=entry.status,
            streamed=entry.streamed,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            total_tokens=usage.total_tokens,
            usage_estimated=usage.estimated,
            latency_ms=int((finished_at - entry.started_at).total_seconds() * 1000),
        )
        if self._store_content:
            row.prompt_content = json.dumps(
                [m.model_dump() for m in entry.request.messages], ensure_ascii=False
            )
            row.completion_content = "".join(entry.completion)
        try:
            async with async_sessionmaker(autocommit(self._engine)).begin() as session:
                session.add(row)
        except (OSError, SQLAlchemyError) as error:
            logger.error("audit_write_failed", error_type=type(error).__name__)
