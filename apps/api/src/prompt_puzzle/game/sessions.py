"""Anonymous sessions: a signed, expiring player ID kept in a cookie."""

import base64
import hashlib
import hmac
from datetime import datetime, timedelta
from uuid import UUID

COOKIE_NAME = "pp_session"
SESSION_LIFETIME = timedelta(days=30)


def _signature(secret: bytes, payload: str) -> str:
    digest = hmac.new(secret, payload.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def sign_session(player_id: UUID, issued_at: datetime, secret: bytes) -> str:
    payload = f"{player_id.hex}.{int(issued_at.timestamp())}"
    return f"{payload}.{_signature(secret, payload)}"


def verify_session(token: str, now: datetime, secret: bytes) -> UUID | None:
    """None if the token was not made with this secret, is malformed or has expired."""
    if len(token) > 200 or token.count(".") != 2:
        return None
    player_hex, issued, signature = token.split(".")
    if not hmac.compare_digest(signature, _signature(secret, f"{player_hex}.{issued}")):
        return None
    try:
        player_id, issued_at = UUID(hex=player_hex), int(issued)
    except ValueError:
        return None
    if not 0 <= now.timestamp() - issued_at <= SESSION_LIFETIME.total_seconds():
        return None
    return player_id
