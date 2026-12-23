import pytest

from prompt_puzzle.cli import main

pytestmark = pytest.mark.db


def test_key_lifecycle(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PP_DATABASE_URL", migrated_database_url)

    assert main(["create-tenant", "acme"]) == 0
    capsys.readouterr()
    assert main(["create-key", "acme", "--expires-in-days", "7"]) == 0
    created = capsys.readouterr()
    key = created.out.strip()
    assert key.startswith("pp_")
    assert "cannot be shown again" in created.err

    assert main(["list-keys"]) == 0
    listing = capsys.readouterr().out
    assert key[:12] in listing
    assert key not in listing
    assert "active" in listing

    assert main(["revoke-key", key[:12]]) == 0
    assert main(["list-keys"]) == 0
    assert "revoked" in capsys.readouterr().out


def test_errors_are_reported_without_a_traceback(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PP_DATABASE_URL", migrated_database_url)

    assert main(["create-key", "nobody"]) == 1
    assert main(["create-tenant", "acme"]) == 0
    assert main(["create-tenant", "acme"]) == 1
    assert main(["disable-tenant", "ghost"]) == 1
    assert main(["revoke-key", "pp_missing"]) == 1
    assert "error:" in capsys.readouterr().err


def test_tenants_can_be_disabled_and_enabled(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PP_DATABASE_URL", migrated_database_url)

    assert main(["create-tenant", "acme"]) == 0
    assert main(["disable-tenant", "acme"]) == 0
    assert main(["enable-tenant", "acme"]) == 0
    assert main(["create-key", "acme", "--expires-in-days", "0"]) == 0
