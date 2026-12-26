"""A thin client for the admin API. The admin key never leaves this object."""

from typing import Any, Literal
from urllib.parse import quote

import httpx

PromptKind = Literal["system", "judge"]
Json = Any

OPERATOR_HEADER = "X-PP-Operator"


class AdminApiError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class AdminClient:
    def __init__(
        self,
        api_url: str,
        api_key: str,
        operator: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_seconds: float = 90,
    ) -> None:
        self._http = httpx.AsyncClient(
            base_url=api_url,
            headers={"Authorization": f"Bearer {api_key}", OPERATOR_HEADER: operator},
            timeout=timeout_seconds,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _call(self, method: str, path: str, **kwargs: Any) -> Json:  # noqa: ANN401
        try:
            response = await self._http.request(method, path, **kwargs)
        except httpx.HTTPError:
            raise AdminApiError(0, "unreachable", "The admin API is unreachable.") from None
        if response.status_code >= 400:
            raise _error(response)
        return response.json() if response.content else None

    # Puzzles

    async def puzzles(self) -> Json:
        return await self._call("GET", "/admin/puzzles")

    async def puzzle(self, slug: str) -> Json:
        return await self._call("GET", f"/admin/puzzles/{_segment(slug)}")

    async def create_puzzle(self, definition: Json) -> Json:
        return await self._call("POST", "/admin/puzzles", json=definition)

    async def update_puzzle(self, slug: str, definition: Json) -> Json:
        return await self._call("PUT", f"/admin/puzzles/{_segment(slug)}", json=definition)

    async def set_published(self, slug: str, published: bool) -> Json:
        return await self._call(
            "PATCH", f"/admin/puzzles/{_segment(slug)}", json={"published": published}
        )

    async def delete_puzzle(self, slug: str) -> None:
        await self._call("DELETE", f"/admin/puzzles/{_segment(slug)}")

    # Prompt versions

    async def prompts(self, slug: str, kind: PromptKind) -> Json:
        return await self._call("GET", f"/admin/puzzles/{_segment(slug)}/prompts/{kind}")

    async def add_prompt(self, slug: str, kind: PromptKind, body: str) -> Json:
        return await self._call(
            "POST", f"/admin/puzzles/{_segment(slug)}/prompts/{kind}", json={"body": body}
        )

    async def restore_prompt(self, slug: str, kind: PromptKind, version: int) -> Json:
        return await self._call(
            "POST", f"/admin/puzzles/{_segment(slug)}/prompts/{kind}/{version}/restore"
        )

    # Prompt Lab

    async def lab(self, request: Json) -> Json:
        return await self._call("POST", "/admin/lab", json=request)

    async def models(self) -> Json:
        return await self._call("GET", "/admin/models")

    # Tenants, keys, usage, audit

    async def players(self, search: str) -> Json:
        return await self._call("GET", "/admin/players", params={"search": search})

    async def set_player_hidden(self, player_id: str, hidden: bool) -> None:
        await self._call("PATCH", f"/admin/players/{_segment(player_id)}", json={"hidden": hidden})

    async def tenants(self) -> Json:
        return await self._call("GET", "/admin/tenants")

    async def create_tenant(self, name: str, requests_per_minute: int, tokens_per_day: int) -> None:
        await self._call(
            "POST",
            "/admin/tenants",
            json={
                "name": name,
                "requests_per_minute": requests_per_minute,
                "tokens_per_day": tokens_per_day,
            },
        )

    async def set_tenant_active(self, name: str, active: bool) -> None:
        await self._call("PATCH", f"/admin/tenants/{_segment(name)}", json={"active": active})

    async def keys(self) -> Json:
        return await self._call("GET", "/admin/keys")

    async def issue_key(self, tenant: str, name: str, expires_in_days: int) -> Json:
        return await self._call(
            "POST",
            f"/admin/tenants/{_segment(tenant)}/keys",
            json={"name": name, "expires_in_days": expires_in_days},
        )

    async def revoke_key(self, prefix: str) -> None:
        await self._call("POST", f"/admin/keys/{_segment(prefix)}/revoke")

    async def usage(self, days: int) -> Json:
        return await self._call("GET", "/admin/usage", params={"days": days})

    async def audit(self, limit: int) -> Json:
        return await self._call("GET", "/admin/audit", params={"limit": limit})


def _segment(value: str) -> str:
    """A path segment that cannot climb out of its route."""
    if not value or "/" in value or value in {".", ".."} or len(value) > 100:
        raise AdminApiError(400, "invalid_argument", f"Not a valid name: {value[:20]!r}")
    return quote(value, safe="")


def _error(response: httpx.Response) -> AdminApiError:
    try:
        error = response.json()["error"]
        return AdminApiError(response.status_code, str(error["code"]), str(error["message"]))
    except (ValueError, KeyError, TypeError):
        return AdminApiError(
            response.status_code, "http_error", f"The admin API returned {response.status_code}."
        )
