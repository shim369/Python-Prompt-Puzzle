import asyncio

import pytest
from sqlalchemy import select

from prompt_puzzle.cli import main
from prompt_puzzle.config import Settings
from prompt_puzzle.db.engine import create_engine
from prompt_puzzle.db.models import PromptVersion
from prompt_puzzle.game.admin import sync_puzzles
from prompt_puzzle.game.content import load_definitions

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


def test_setup_game_is_repeatable(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PP_DATABASE_URL", migrated_database_url)

    assert main(["setup-game"]) == 0
    assert capsys.readouterr().out == (
        "game tenant game: created; puzzles: 10 created, 0 updated, 1 new judge prompt versions\n"
    )
    assert main(["setup-game"]) == 0
    assert capsys.readouterr().out == (
        "game tenant game: ok; puzzles: 0 created, 10 updated, 0 new judge prompt versions\n"
    )
    assert main(["list-keys"]) == 0
    assert "game-internal" in capsys.readouterr().out


def test_changed_judge_prompts_get_a_new_version(migrated_database_url: str) -> None:
    async def run() -> list[tuple[int, str]]:
        engine = create_engine(Settings(database_url=migrated_database_url))
        try:
            definitions = load_definitions()
            await sync_puzzles(engine, definitions)
            changed = [
                d.model_copy(update={"judge_prompt": "Stricter rubric."}) if d.judge_prompt else d
                for d in definitions
            ]
            assert (await sync_puzzles(engine, changed)).new_judge_versions == 1
            async with engine.connect() as connection:
                rows = await connection.execute(
                    select(PromptVersion.version, PromptVersion.body).order_by(
                        PromptVersion.version
                    )
                )
                return [(version, body) for version, body in rows]
        finally:
            await engine.dispose()

    versions = asyncio.run(run())

    assert [version for version, _ in versions] == [1, 2]
    assert versions[1][1] == "Stricter rubric."
