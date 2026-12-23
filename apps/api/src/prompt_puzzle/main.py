"""Application factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from prompt_puzzle import health
from prompt_puzzle.clock import Clock, utc_now
from prompt_puzzle.config import Settings
from prompt_puzzle.db.engine import create_engine
from prompt_puzzle.gateway.audit import AuditWriter
from prompt_puzzle.gateway.errors import install_error_handlers
from prompt_puzzle.gateway.router import router as gateway_router
from prompt_puzzle.gateway.routing import ModelRouter, build_router
from prompt_puzzle.gateway.service import GatewayService
from prompt_puzzle.logging import configure_logging
from prompt_puzzle.middleware import BodySizeLimitMiddleware, RequestContextMiddleware


def create_app(
    settings: Settings | None = None,
    *,
    clock: Clock = utc_now,
    model_router: ModelRouter | None = None,
) -> FastAPI:
    """Build the app. Run with `uvicorn --factory prompt_puzzle.main:create_app`.

    `clock` and `model_router` exist for tests.
    """
    settings = settings or Settings()
    configure_logging(settings)
    engine = create_engine(settings)
    model_router = model_router or build_router(settings, engine, clock)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        await model_router.aclose()
        await engine.dispose()

    app = FastAPI(title="Prompt Puzzle API", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.state.clock = clock
    app.state.gateway = GatewayService(
        engine,
        model_router,
        AuditWriter(engine, store_content=settings.audit_store_content),
        clock,
    )
    install_error_handlers(app)
    # The last one added runs first: request IDs cover even rejected oversized bodies.
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_bytes)
    app.add_middleware(RequestContextMiddleware)
    app.include_router(health.router)
    app.include_router(gateway_router)
    return app
