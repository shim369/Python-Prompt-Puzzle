import pytest
from pydantic import ValidationError

from prompt_puzzle.config import Settings


def test_reads_prefixed_environment_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PP_DATABASE_URL", "postgresql://localhost/db")
    monkeypatch.setenv("PP_LOG_LEVEL", "WARNING")

    settings = Settings()

    assert settings.log_level == "WARNING"
    assert settings.database_url.get_secret_value() == "postgresql://localhost/db"


def test_prompt_logging_is_off_by_default(settings: Settings) -> None:
    assert settings.log_prompt_content is False


def test_database_url_is_required() -> None:
    with pytest.raises(ValidationError, match="database_url"):
        Settings()


def test_database_password_is_not_exposed(settings: Settings) -> None:
    assert "dummy-pw" not in repr(settings)

    with pytest.raises(ValidationError) as error:
        Settings(database_url="mysql://user:dummy-pw@localhost/db")
    assert "postgresql://" in str(error.value)
    assert "dummy-pw" not in str(error.value)


def test_blank_provider_settings_leave_providers_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PP_DATABASE_URL", "postgresql://localhost/db")
    monkeypatch.setenv("PP_GEMINI_API_KEY", "")
    monkeypatch.setenv("PP_OLLAMA_BASE_URL", " ")

    settings = Settings()

    assert settings.gemini_api_key is None
    assert settings.ollama_base_url is None


def test_model_routes_are_read_as_json(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PP_DATABASE_URL", "postgresql://localhost/db")
    monkeypatch.setenv("PP_MODEL_ROUTES", '{"local": "ollama/qwen3:0.6b"}')

    assert Settings().model_routes == {"local": "ollama/qwen3:0.6b"}
