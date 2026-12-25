"""Settings from PP_ADMIN_* environment variables."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

# Chainlit turns on a data layer by itself when either is set. The console stores nothing.
FORBIDDEN_VARIABLES = ("DATABASE_URL", "LITERAL_API_KEY")


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    api_url: str
    api_key: str
    # For local development only: signs everyone in under this name without Entra ID.
    local_operator: str | None

    def __repr__(self) -> str:
        return (
            f"Settings(api_url={self.api_url!r}, api_key='***', "
            f"local_operator={self.local_operator!r})"
        )


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env
    present = [name for name in FORBIDDEN_VARIABLES if env.get(name)]
    if present:
        raise ConfigError(f"unset {', '.join(present)}: the console must not store chats")
    api_url = env.get("PP_ADMIN_API_URL", "http://127.0.0.1:8000").rstrip("/")
    if urlsplit(api_url).scheme not in {"http", "https"}:
        raise ConfigError("PP_ADMIN_API_URL must be an http or https URL")
    api_key = env.get("PP_ADMIN_API_KEY", "")
    if not api_key.startswith("pp_"):
        raise ConfigError("set PP_ADMIN_API_KEY to an admin key (prompt-puzzle create-key --admin)")
    local_operator = env.get("PP_ADMIN_LOCAL_OPERATOR", "").strip() or None
    return Settings(api_url=api_url, api_key=api_key, local_operator=local_operator)
