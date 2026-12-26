"""Application settings, read from PP_* environment variables."""

import re
from enum import StrEnum
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from prompt_puzzle.db.url import parse_database_url

_MODEL_NAME = re.compile(r"[A-Za-z0-9._:-]{1,100}")
_ROUTE_TARGET = re.compile(r"(mock|gemini|ollama)/[A-Za-z0-9._:/-]{1,100}")


class LogLevel(StrEnum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


class Settings(BaseSettings):
    # hide_input_in_errors keeps secrets out of startup validation errors.
    model_config = SettingsConfigDict(
        env_prefix="PP_",
        env_file=".env",
        extra="ignore",
        frozen=True,
        hide_input_in_errors=True,
    )

    environment: str = Field(default="local", max_length=32)
    log_level: LogLevel = LogLevel.INFO
    log_prompt_content: bool = False

    # Request traces go to Application Insights only when this is set.
    applicationinsights_connection_string: SecretStr | None = None
    trace_sample_ratio: float = Field(default=0.5, ge=0, le=1)

    database_url: SecretStr
    database_timeout_seconds: float = Field(default=3.0, gt=0, le=30)
    max_request_bytes: int = Field(default=262_144, ge=1_024, le=10_485_760)

    # Logical model name -> "provider/upstream model". Routes to providers that are not
    # configured below are dropped at startup with a warning.
    model_routes: dict[str, str] = Field(
        default={"default": "gemini/gemini-3.5-flash-lite", "mock": "mock/mock"},
        max_length=20,
    )
    upstream_timeout_seconds: float = Field(default=20.0, gt=0, le=120)
    audit_store_content: bool = False

    # Gemini is enabled by setting the API key. Limits sit below the free tier's own.
    gemini_api_key: SecretStr | None = None
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    gemini_reasoning_effort: Literal["minimal", "low", "medium", "high"] | None = "minimal"
    gemini_requests_per_minute: int = Field(default=10, ge=0)
    gemini_requests_per_day: int = Field(default=200, ge=0)
    gemini_tokens_per_day: int = Field(default=500_000, ge=0)

    # Ollama is enabled by setting its URL, for example http://localhost:11434/v1.
    ollama_base_url: str | None = None

    # Game. Without a session secret, players cannot start sessions.
    session_secret: SecretStr | None = Field(default=None, min_length=32)
    session_cookie_secure: bool = True
    game_tenant: str = Field(default="game", max_length=100)
    game_model: str = Field(default="default", max_length=100)
    judge_model: str = Field(default="default", max_length=100)
    player_requests_per_minute: int = Field(default=10, ge=1)
    player_tokens_per_day: int = Field(default=20_000, ge=1)

    @field_validator(
        "applicationinsights_connection_string",
        "gemini_api_key",
        "ollama_base_url",
        "session_secret",
        mode="before",
    )
    @classmethod
    def _blank_means_unset(cls, value: object) -> object:
        # `PP_GEMINI_API_KEY=` in a copied .env.example must not enable Gemini with no key.
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("model_routes")
    @classmethod
    def _check_model_routes(cls, routes: dict[str, str]) -> dict[str, str]:
        for model, target in routes.items():
            if not _MODEL_NAME.fullmatch(model) or not _ROUTE_TARGET.fullmatch(target):
                raise ValueError(f"invalid route {model!r}: expected 'name': 'provider/model'")
        return routes

    @field_validator("database_url")
    @classmethod
    def _check_database_url(cls, value: SecretStr) -> SecretStr:
        # Fail at startup rather than on the first query.
        parse_database_url(value.get_secret_value())
        return value
