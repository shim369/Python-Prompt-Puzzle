from datetime import UTC, datetime, timedelta
from uuid import uuid4

from prompt_puzzle.game.sessions import sign_session, verify_session

SECRET = b"s" * 32
NOW = datetime(2026, 12, 24, tzinfo=UTC)


def test_round_trip() -> None:
    player = uuid4()

    assert verify_session(sign_session(player, NOW, SECRET), NOW, SECRET) == player


def test_tampering_and_other_secrets_are_rejected() -> None:
    token = sign_session(uuid4(), NOW, SECRET)
    player_hex, issued, signature = token.split(".")

    assert verify_session(f"{uuid4().hex}.{issued}.{signature}", NOW, SECRET) is None
    assert verify_session(f"{player_hex}.{int(issued) + 1}.{signature}", NOW, SECRET) is None
    assert verify_session(token, NOW, b"t" * 32) is None
    for garbage in ("", "a.b", "a.b.c.d", "x" * 300, "zz.1.sig"):
        assert verify_session(garbage, NOW, SECRET) is None


def test_sessions_expire_after_30_days() -> None:
    token = sign_session(uuid4(), NOW, SECRET)

    assert verify_session(token, NOW + timedelta(days=30), SECRET) is not None
    assert verify_session(token, NOW + timedelta(days=30, seconds=1), SECRET) is None
    assert verify_session(token, NOW - timedelta(seconds=1), SECRET) is None
