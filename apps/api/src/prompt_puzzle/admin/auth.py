"""Who may call the admin API: admin keys only, with the operator named for the audit log.

The admin console holds an admin key and sits behind Microsoft Entra ID. It passes the
signed-in operator in `X-PP-Operator`; the API trusts that name only as far as it trusts
the key, so it is a label for the audit log, not a credential.
"""

import re
from dataclasses import dataclass
from typing import Annotated

import structlog
from fastapi import Depends, Request
from sqlalchemy import select

from prompt_puzzle.db.models import ApiKey
from prompt_puzzle.gateway.errors import GatewayError
from prompt_puzzle.gateway.keys import Principal
from prompt_puzzle.gateway.limits import Limit, minute_start, seconds_until_next_minute, try_hit_all
from prompt_puzzle.gateway.router import require_principal

OPERATOR_HEADER = "X-PP-Operator"
_OPERATOR = re.compile(r"^[\w@.+\- ]{1,100}$")


@dataclass(frozen=True)
class AdminPrincipal:
    principal: Principal
    key_prefix: str
    operator: str


async def require_admin(
    request: Request, principal: Annotated[Principal, Depends(require_principal)]
) -> AdminPrincipal:
    engine = request.app.state.engine
    async with engine.connect() as connection:
        row = (
            await connection.execute(
                select(ApiKey.is_admin, ApiKey.prefix).where(ApiKey.id == principal.api_key_id)
            )
        ).one()
    is_admin, prefix = row
    if not is_admin:
        raise GatewayError(
            403, "permission_error", "admin_key_required", "this key cannot use the admin API"
        )
    operator = request.headers.get(OPERATOR_HEADER, "").strip()
    if not operator:
        operator = f"key:{prefix}"
    elif not _OPERATOR.fullmatch(operator):
        raise GatewayError(
            400,
            "invalid_request_error",
            "invalid_operator",
            f"{OPERATOR_HEADER} is not a valid name",
        )
    now = request.app.state.clock()
    # The key's own per-minute limit also bounds admin calls.
    limit = Limit(
        f"admin:{principal.api_key_id}", minute_start(now), principal.key_requests_per_minute
    )
    if not await try_hit_all(engine, [limit]):
        raise GatewayError(
            429,
            "rate_limit_error",
            "rate_limited",
            "too many admin requests; wait a minute",
            headers={"Retry-After": str(seconds_until_next_minute(now))},
        )
    structlog.contextvars.bind_contextvars(operator=operator)
    return AdminPrincipal(principal=principal, key_prefix=prefix, operator=operator)


AdminDep = Annotated[AdminPrincipal, Depends(require_admin)]
