"""Application factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from prompt_puzzle import health
from prompt_puzzle.config import Settings
from prompt_puzzle.db.engine import create_engine
from prompt_puzzle.gateway.router import router as gateway_router
from prompt_puzzle.logging import configure_logging
from prompt_puzzle.middleware import RequestContextMiddleware


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the app. Run with `uvicorn --factory prompt_puzzle.main:create_app`."""
    settings = settings or Settings()
    configure_logging(settings)
    engine = create_engine(settings)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        await engine.dispose()

    app = FastAPI(title="Prompt Puzzle API", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.add_middleware(RequestContextMiddleware)
    app.include_router(health.router)
    app.include_router(gateway_router)
    return app
