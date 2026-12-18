"""Application settings, read from PP_* environment variables."""

from enum import StrEnum

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from prompt_puzzle.db.url import parse_database_url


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

    database_url: SecretStr
    database_timeout_seconds: float = Field(default=3.0, gt=0, le=30)

    @field_validator("database_url")
    @classmethod
    def _check_database_url(cls, value: SecretStr) -> SecretStr:
        # Fail at startup rather than on the first query.
        parse_database_url(value.get_secret_value())
        return value
