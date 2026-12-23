import pytest
from pydantic import SecretStr, ValidationError

from helpers import UNREACHABLE_DATABASE_URL
from prompt_puzzle.clock import utc_now
from prompt_puzzle.config import Settings
from prompt_puzzle.db.engine import create_engine
from prompt_puzzle.gateway.routing import build_router


async def test_routes_to_unconfigured_providers_are_dropped(settings: Settings) -> None:
    router = build_router(settings, create_engine(settings), utc_now)

    assert router.models() == ["mock"]
    assert router.resolve("default") is None


async def test_configured_providers_are_quota_guarded() -> None:
    settings = Settings(
        database_url=UNREACHABLE_DATABASE_URL,
        gemini_api_key=SecretStr("test-key"),
        ollama_base_url="http://localhost:11434/v1",
        model_routes={"default": "gemini/gemini-3.5-flash-lite", "local": "ollama/qwen3:0.6b"},
    )
    router = build_router(settings, create_engine(settings), utc_now)

    default, local = router.resolve("default"), router.resolve("local")
    assert default is not None
    assert local is not None
    assert (default.provider.name, default.upstream_model) == ("gemini", "gemini-3.5-flash-lite")
    assert (local.provider.name, local.upstream_model) == ("ollama", "qwen3:0.6b")
    assert type(default.provider).__name__ == "QuotaGuardedProvider"
    await router.aclose()


@pytest.mark.parametrize(
    "routes", [{"default": "openai/gpt-5"}, {"default": "gemini"}, {"bad name": "mock/mock"}]
)
def test_invalid_routes_fail_at_startup(routes: dict[str, str]) -> None:
    with pytest.raises(ValidationError, match="invalid route"):
        Settings(database_url=UNREACHABLE_DATABASE_URL, model_routes=routes)
