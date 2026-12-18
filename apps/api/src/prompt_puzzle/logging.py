"""Structured JSON logging that leaves prompt text and secrets out by default."""

import logging
import sys
from collections.abc import Mapping
from typing import Any

import structlog
from structlog.typing import EventDict, Processor, WrappedLogger

from prompt_puzzle.config import Settings

REDACTED = "[REDACTED]"

# Matched by exact key, so counters such as `prompt_tokens` stay visible.
PROMPT_KEYS = frozenset({"prompt", "messages", "content", "input", "output", "completion"})
SECRET_KEYS = frozenset(
    {"api_key", "authorization", "cookie", "database_url", "password", "secret", "token"}
)


def _redact(value: Any, keys: frozenset[str]) -> Any:  # noqa: ANN401 - log values are arbitrary
    if isinstance(value, Mapping):
        return {
            key: REDACTED if str(key).lower() in keys else _redact(item, keys)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_redact(item, keys) for item in value]
    return value


def make_redactor(*, log_prompt_content: bool) -> Processor:
    """Secrets are always redacted; prompt text is too unless explicitly enabled."""
    keys = SECRET_KEYS if log_prompt_content else SECRET_KEYS | PROMPT_KEYS

    def redact(_logger: WrappedLogger, _method: str, event_dict: EventDict) -> EventDict:
        return {
            key: REDACTED if key.lower() in keys else _redact(value, keys)
            for key, value in event_dict.items()
        }

    return redact


def _drop_color_message(_logger: WrappedLogger, _method: str, event_dict: EventDict) -> EventDict:
    """Uvicorn attaches a second copy of each message with terminal colors."""
    event_dict.pop("color_message", None)
    return event_dict


def configure_logging(settings: Settings) -> None:
    """Send structlog and standard library logs (uvicorn etc.) to stdout as JSON."""
    shared: list[Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.stdlib.ExtraAdder(),
        structlog.processors.TimeStamper(fmt="iso", utc=True),
    ]
    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            foreign_pre_chain=shared,
            processors=[
                structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                _drop_color_message,
                make_redactor(log_prompt_content=settings.log_prompt_content),
                # Plain tracebacks: the dict formatter would include local variables.
                structlog.processors.format_exc_info,
                structlog.processors.JSONRenderer(ensure_ascii=False),
            ],
        )
    )
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(settings.log_level)
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True
    # Uvicorn's access log includes query strings; RequestContextMiddleware replaces it.
    access_logger = logging.getLogger("uvicorn.access")
    access_logger.handlers = []
    access_logger.propagate = False
