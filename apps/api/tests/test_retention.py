"""What `purge` deletes and what it keeps."""

import asyncio
from datetime import timedelta
from uuid import uuid7

import pytest
from sqlalchemy import insert, select

from game_support import query, setup_game
from helpers import FakeClock
from prompt_puzzle.cli import main
from prompt_puzzle.config import Settings
from prompt_puzzle.db.engine import create_engine
from prompt_puzzle.db.models import ApiKey, AuditLog, Player, Puzzle, RateCounter, Submission
from prompt_puzzle.retention import PurgeReport, purge

pytestmark = pytest.mark.db


def _purge(database_url: str, clock: FakeClock) -> PurgeReport:
    async def run() -> PurgeReport:
        engine = create_engine(Settings(database_url=database_url))
        try:
            return await purge(engine, clock())
        finally:
            await engine.dispose()

    return asyncio.run(run())


def test_purge_keeps_rankings_and_recent_records(
    migrated_database_url: str, clock: FakeClock
) -> None:
    url = migrated_database_url
    setup_game(url)
    now = clock()
    old, recent = now - timedelta(days=32), now - timedelta(days=29)
    puzzle = query(url, select(Puzzle.id).limit(1))[0][0]
    key, tenant = query(url, select(ApiKey.id, ApiKey.tenant_id).limit(1))[0]

    def player(nickname: str, created_at: object) -> object:
        ident = uuid7()
        values = {"id": ident, "nickname": nickname, "consented_at": created_at}
        query(url, insert(Player).values(**values, created_at=created_at))
        return ident

    def submission(player_id: object, status: str, at: object, attempt: int) -> None:
        query(
            url,
            insert(Submission).values(
                id=uuid7(),
                created_at=at,
                player_id=player_id,
                puzzle_id=puzzle,
                attempt=attempt,
                status=status,
                reason_code="x",
                reason="x",
                prompt_tokens=3,
            ),
        )

    ranked = player("ranked", old)
    submission(ranked, "failed", old, 1)
    submission(ranked, "passed", old, 2)
    gone = player("gone", old)
    submission(gone, "demo", old, 1)
    active = player("active", old)
    submission(active, "failed", recent, 1)
    player("new", recent)
    for at in (old, recent):
        query(
            url,
            insert(AuditLog).values(
                id=uuid7(), created_at=at, tenant_id=tenant, api_key_id=key, model="m", status="ok"
            ),
        )
        query(url, insert(RateCounter).values(scope="s", window_start=at, hits=1))

    report = _purge(url, clock)

    assert (report.submissions, report.audit_logs, report.rate_counters, report.players) == (
        2,
        1,
        1,
        1,
    )
    assert report.database_bytes > 0
    assert {n for (n,) in query(url, select(Player.nickname))} == {"ranked", "active", "new"}
    assert sorted(query(url, select(Submission.status))) == [("failed",), ("passed",)]
    # A second run finds nothing.
    again = _purge(url, clock)
    assert again.submissions == again.audit_logs == again.rate_counters == again.players == 0


def test_purge_command_fails_when_the_database_is_too_large(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PP_DATABASE_URL", migrated_database_url)

    assert main(["purge"]) == 0
    assert "deleted: 0 submissions" in capsys.readouterr().out
    assert main(["purge", "--max-mb", "0"]) == 1
    assert "larger than 0 MB" in capsys.readouterr().err
