"""Application factory."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from opentelemetry.sdk.trace.export import SpanExporter

from prompt_puzzle import health
from prompt_puzzle.admin.router import router as admin_router
from prompt_puzzle.admin.service import AdminService
from prompt_puzzle.clock import Clock, utc_now
from prompt_puzzle.config import Settings
from prompt_puzzle.db.engine import create_engine
from prompt_puzzle.game.router import router as game_router
from prompt_puzzle.game.service import GameLimits, GameService
from prompt_puzzle.gateway.audit import AuditWriter
from prompt_puzzle.gateway.errors import install_error_handlers
from prompt_puzzle.gateway.router import router as gateway_router
from prompt_puzzle.gateway.routing import ModelRouter, build_router, gemini_limits
from prompt_puzzle.gateway.service import GatewayService
from prompt_puzzle.logging import configure_logging
from prompt_puzzle.middleware import BodySizeLimitMiddleware, RequestContextMiddleware
from prompt_puzzle.scoring.tokens import load_tokenizer
from prompt_puzzle.telemetry import install_telemetry


def create_app(
    settings: Settings | None = None,
    *,
    clock: Clock = utc_now,
    model_router: ModelRouter | None = None,
    span_exporter: SpanExporter | None = None,
) -> FastAPI:
    """Build the app. Run with `uvicorn --factory prompt_puzzle.main:create_app`.

    `clock`, `model_router` and `span_exporter` exist for tests.
    """
    settings = settings or Settings()
    configure_logging(settings)
    engine = create_engine(settings)
    model_router = model_router or build_router(settings, engine, clock)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        load_tokenizer()
        yield
        await model_router.aclose()
        await engine.dispose()
        if tracing is not None:
            # Sends what is still buffered, which blocks.
            await asyncio.to_thread(tracing.shutdown)

    app = FastAPI(title="Prompt Puzzle API", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.state.clock = clock
    gateway = GatewayService(
        engine,
        model_router,
        AuditWriter(engine, store_content=settings.audit_store_content),
        clock,
    )
    app.state.gateway = gateway
    app.state.game = GameService(
        engine,
        gateway,
        GameLimits(
            model=settings.game_model,
            judge_model=settings.judge_model,
            player_requests_per_minute=settings.player_requests_per_minute,
            player_tokens_per_day=settings.player_tokens_per_day,
            tenant=settings.game_tenant,
        ),
        clock,
    )
    app.state.admin = AdminService(
        engine,
        gateway,
        clock,
        game_tenant=settings.game_tenant,
        upstreams={"gemini": gemini_limits(settings)} if settings.gemini_api_key else {},
    )
    install_error_handlers(app)
    # The last one added runs first: request IDs cover even rejected oversized bodies.
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_bytes)
    app.add_middleware(RequestContextMiddleware)
    app.include_router(health.router)
    app.include_router(gateway_router)
    app.include_router(game_router)
    app.include_router(admin_router)
    tracing = install_telemetry(app, settings, span_exporter)
    return app
