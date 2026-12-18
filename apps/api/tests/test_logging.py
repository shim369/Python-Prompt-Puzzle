import json
import logging
from typing import Any

import pytest
import structlog

from prompt_puzzle.config import Settings
from prompt_puzzle.logging import REDACTED, configure_logging


def _last_record(capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    record: dict[str, Any] = json.loads(capsys.readouterr().out.splitlines()[-1])
    return record


def test_prompt_text_and_secrets_are_redacted(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(settings)

    structlog.stdlib.get_logger("test").info(
        "llm_call",
        prompt="my prompt",
        request={"messages": [{"role": "user", "content": "nested prompt"}]},
        items=[{"Authorization": "Bearer abc"}],
        prompt_tokens=12,
    )

    record = _last_record(capsys)
    assert record["event"] == "llm_call"
    assert record["level"] == "info"
    assert record["prompt"] == REDACTED
    assert record["request"] == {"messages": REDACTED}
    assert record["items"] == [{"Authorization": REDACTED}]
    assert record["prompt_tokens"] == 12


def test_opting_in_shows_prompts_but_never_secrets(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(settings.model_copy(update={"log_prompt_content": True}))

    structlog.stdlib.get_logger("test").info("llm_call", prompt="my prompt", api_key="abc")

    record = _last_record(capsys)
    assert record["prompt"] == "my prompt"
    assert record["api_key"] == REDACTED


def test_standard_library_logs_are_json_and_redacted(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(settings)

    logging.getLogger("uvicorn.error").warning("hello %s", "world", extra={"prompt": "secret"})

    record = _last_record(capsys)
    assert record["event"] == "hello world"
    assert record["logger"] == "uvicorn.error"
    assert record["prompt"] == REDACTED


def test_tracebacks_do_not_include_local_variables(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(settings)

    def fail(user_text: str) -> None:
        raise RuntimeError(len(user_text))

    try:
        fail("".join(["private", "-", "text"]))
    except RuntimeError:
        structlog.stdlib.get_logger("test").exception("failed")

    record = _last_record(capsys)
    assert "RuntimeError" in record["exception"]
    assert "private-text" not in record["exception"]


def test_uvicorn_access_log_is_silenced(settings: Settings) -> None:
    """It would write query strings, which may contain user input."""
    configure_logging(settings)

    assert logging.getLogger("uvicorn.access").hasHandlers() is False
