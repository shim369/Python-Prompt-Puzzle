import pytest

from prompt_puzzle_admin.config import ConfigError, load_settings


def test_settings() -> None:
    settings = load_settings(
        {"PP_ADMIN_API_URL": "http://api:8000/", "PP_ADMIN_API_KEY": "pp_secret"}
    )

    assert (settings.api_url, settings.local_operator) == ("http://api:8000", None)
    assert "pp_secret" not in repr(settings)
    local = load_settings({"PP_ADMIN_API_KEY": "pp_x", "PP_ADMIN_LOCAL_OPERATOR": " dev "})
    assert (local.api_url, local.local_operator) == ("http://127.0.0.1:8000", "dev")


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({}, "PP_ADMIN_API_KEY"),
        ({"PP_ADMIN_API_KEY": "sk-other"}, "PP_ADMIN_API_KEY"),
        ({"PP_ADMIN_API_KEY": "pp_x", "PP_ADMIN_API_URL": "file:///etc"}, "http"),
        ({"PP_ADMIN_API_KEY": "pp_x", "DATABASE_URL": "postgresql://x"}, "DATABASE_URL"),
        ({"PP_ADMIN_API_KEY": "pp_x", "LITERAL_API_KEY": "lsk"}, "LITERAL_API_KEY"),
    ],
)
def test_bad_settings(env: dict[str, str], message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        load_settings(env)
