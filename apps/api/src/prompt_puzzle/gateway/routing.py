"""Logical model names, as clients see them, mapped to a provider and an upstream model."""

from collections.abc import Mapping
from dataclasses import dataclass

import structlog
from sqlalchemy.ext.asyncio import AsyncEngine

from prompt_puzzle.clock import Clock
from prompt_puzzle.config import Settings
from prompt_puzzle.gateway.limits import DatabaseUpstreamQuota, UpstreamLimits
from prompt_puzzle.providers import LLMProvider, MockProvider
from prompt_puzzle.providers.demo_mode import QuotaGuardedProvider, UnlimitedQuota
from prompt_puzzle.providers.openai_compatible import OpenAICompatibleProvider

logger = structlog.stdlib.get_logger(__name__)


@dataclass(frozen=True)
class Route:
    provider: LLMProvider
    upstream_model: str


class ModelRouter:
    def __init__(self, routes: Mapping[str, Route]) -> None:
        self._routes = dict(routes)

    def resolve(self, model: str) -> Route | None:
        return self._routes.get(model)

    def models(self) -> list[str]:
        return sorted(self._routes)

    async def aclose(self) -> None:
        for provider in {id(r.provider): r.provider for r in self._routes.values()}.values():
            await provider.aclose()


def build_router(settings: Settings, engine: AsyncEngine, clock: Clock) -> ModelRouter:
    """Every provider except Mock is wrapped in QuotaGuardedProvider, with Mock as demo."""
    demo = MockProvider()
    providers: dict[str, LLMProvider] = {"mock": demo}
    if settings.gemini_api_key is not None:
        gemini = OpenAICompatibleProvider(
            "gemini",
            settings.gemini_base_url,
            settings.gemini_api_key,
            timeout_seconds=settings.upstream_timeout_seconds,
            reasoning_effort=settings.gemini_reasoning_effort,
        )
        limits = gemini_limits(settings)
        providers["gemini"] = QuotaGuardedProvider(
            gemini, demo, DatabaseUpstreamQuota(engine, "gemini", limits, clock)
        )
    if settings.ollama_base_url is not None:
        ollama = OpenAICompatibleProvider(
            "ollama", settings.ollama_base_url, timeout_seconds=settings.upstream_timeout_seconds
        )
        # Local and free, so no quota; the guard still provides the fallback on failure.
        providers["ollama"] = QuotaGuardedProvider(ollama, demo, UnlimitedQuota())

    routes: dict[str, Route] = {}
    for model, target in settings.model_routes.items():
        provider_name, _, upstream_model = target.partition("/")
        provider = providers.get(provider_name)
        if provider is None:
            logger.warning("model_route_disabled", model=model, provider=provider_name)
            continue
        routes[model] = Route(provider=provider, upstream_model=upstream_model)
    return ModelRouter(routes)


def gemini_limits(settings: Settings) -> UpstreamLimits:
    return UpstreamLimits(
        requests_per_minute=settings.gemini_requests_per_minute,
        requests_per_day=settings.gemini_requests_per_day,
        tokens_per_day=settings.gemini_tokens_per_day,
    )
