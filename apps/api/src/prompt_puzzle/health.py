"""Liveness and readiness probes."""

import asyncio
from typing import Literal

import structlog
from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from prompt_puzzle.config import Settings
from prompt_puzzle.db.engine import autocommit

logger = structlog.stdlib.get_logger(__name__)
router = APIRouter(tags=["health"])


class Health(BaseModel):
    status: Literal["ok", "unavailable"]


@router.get("/healthz")
async def healthz() -> Health:
    """The process is up. Does not touch dependencies, so a DB outage causes no restarts."""
    return Health(status="ok")


@router.get("/readyz", responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": Health}})
async def readyz(request: Request, response: Response) -> Health:
    """The service can take traffic: the database answers within the timeout."""
    engine: AsyncEngine = request.app.state.engine
    settings: Settings = request.app.state.settings
    try:
        async with asyncio.timeout(settings.database_timeout_seconds):
            async with autocommit(engine).connect() as connection:
                await connection.execute(text("SELECT 1"))
    except (OSError, SQLAlchemyError) as error:  # TimeoutError is an OSError
        # Log the type only: driver messages can include connection details.
        logger.warning("readiness_check_failed", error_type=type(error).__name__)
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return Health(status="unavailable")
    return Health(status="ok")
