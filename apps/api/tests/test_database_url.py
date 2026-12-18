import ssl

import pytest

from prompt_puzzle.db.url import parse_database_url

NEON_URL = (
    "postgresql://user:dummy-pw@ep-example.ap-southeast-1.aws.neon.tech/db"
    "?sslmode=require&channel_binding=require"
)


def test_neon_connection_string_works_as_issued() -> None:
    target = parse_database_url(NEON_URL)

    assert target.url.drivername == "postgresql+asyncpg"
    assert target.url.host == "ep-example.ap-southeast-1.aws.neon.tech"
    assert dict(target.url.query) == {}
    assert isinstance(target.ssl, ssl.SSLContext)
    assert target.ssl.verify_mode is ssl.CERT_REQUIRED
    assert target.ssl.check_hostname is True


def test_remote_hosts_use_tls_even_when_the_url_does_not_ask() -> None:
    assert parse_database_url("postgresql://u:p@db.example.com/db").ssl is not False


@pytest.mark.parametrize(
    "url", ["postgresql://u:p@localhost/db", "postgresql://u:p@db.example.com/db?sslmode=disable"]
)
def test_tls_is_off_for_loopback_or_on_explicit_request(url: str) -> None:
    assert parse_database_url(url).ssl is False


@pytest.mark.parametrize(
    "url",
    [
        "not a url with dummy-pw",
        "mysql://u:dummy-pw@localhost/db",
        "postgresql://u:dummy-pw@localhost",
        "postgresql://u:dummy-pw@localhost/db?sslmode=prefer",
    ],
)
def test_invalid_urls_are_rejected_without_leaking_the_password(url: str) -> None:
    with pytest.raises(ValueError, match=r"must|valid") as error:
        parse_database_url(url)
    assert "dummy-pw" not in str(error.value)
