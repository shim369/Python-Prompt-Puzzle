"""The admin API under /admin. Admin keys only; see admin/auth.py.

Like the game API, it is never exposed to the internet: only the admin console calls it.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status

from prompt_puzzle.admin.auth import AdminDep
from prompt_puzzle.admin.schemas import (
    AuditEntryOut,
    IssuedKeyOut,
    KeyOut,
    LabRequest,
    LabResult,
    NewKey,
    NewPromptVersion,
    NewTenant,
    PlayerChange,
    PlayerOut,
    PromptVersionOut,
    PublishChange,
    PuzzleDetail,
    PuzzleSummary,
    TenantChange,
    TenantOut,
    UsageReport,
)
from prompt_puzzle.admin.service import AdminService
from prompt_puzzle.game.admin import PromptKind
from prompt_puzzle.game.content import PuzzleDefinition

router = APIRouter(prefix="/admin", tags=["admin"])


def get_service(request: Request) -> AdminService:
    service: AdminService = request.app.state.admin
    return service


ServiceDep = Annotated[AdminService, Depends(get_service)]


@router.get("/puzzles")
async def list_puzzles(_admin: AdminDep, service: ServiceDep) -> list[PuzzleSummary]:
    return await service.list_puzzles()


@router.post("/puzzles", status_code=status.HTTP_201_CREATED)
async def create_puzzle(
    body: PuzzleDefinition, admin: AdminDep, service: ServiceDep
) -> PuzzleDetail:
    return await service.create_puzzle(admin, body)


@router.get("/puzzles/{slug}")
async def get_puzzle(slug: str, _admin: AdminDep, service: ServiceDep) -> PuzzleDetail:
    return await service.get_puzzle(slug)


@router.put("/puzzles/{slug}")
async def update_puzzle(
    slug: str, body: PuzzleDefinition, admin: AdminDep, service: ServiceDep
) -> PuzzleDetail:
    """Replace the whole definition. Changed prompts become new versions."""
    return await service.update_puzzle(admin, slug, body)


@router.patch("/puzzles/{slug}")
async def set_published(
    slug: str, body: PublishChange, admin: AdminDep, service: ServiceDep
) -> PuzzleDetail:
    return await service.set_published(admin, slug, body.published)


@router.delete("/puzzles/{slug}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_puzzle(slug: str, admin: AdminDep, service: ServiceDep) -> Response:
    """Only for puzzles nobody has played. Unpublish the others."""
    await service.delete_puzzle(admin, slug)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/puzzles/{slug}/prompts/{kind}")
async def list_prompts(
    slug: str, kind: PromptKind, _admin: AdminDep, service: ServiceDep
) -> list[PromptVersionOut]:
    """Newest first. `in_use` marks the version the game uses."""
    return await service.list_prompts(slug, kind)


@router.post("/puzzles/{slug}/prompts/{kind}")
async def add_prompt(
    slug: str, kind: PromptKind, body: NewPromptVersion, admin: AdminDep, service: ServiceDep
) -> list[PromptVersionOut]:
    """A new version, used from the next submission. An empty system prompt means none."""
    return await service.add_prompt(admin, slug, kind, body.body)


@router.post("/puzzles/{slug}/prompts/{kind}/{version}/restore")
async def restore_prompt(
    slug: str, kind: PromptKind, version: int, admin: AdminDep, service: ServiceDep
) -> list[PromptVersionOut]:
    """Roll back by adding a copy of an earlier version."""
    return await service.restore_prompt(admin, slug, kind, version)


@router.post("/lab")
async def lab(body: LabRequest, admin: AdminDep, service: ServiceDep) -> LabResult:
    """Try a prompt with any stored or draft prompt versions and any model. Not recorded."""
    return await service.lab(admin, body)


@router.get("/models")
async def list_models(_admin: AdminDep, service: ServiceDep) -> list[str]:
    return service.models()


@router.get("/players")
async def list_players(
    _admin: AdminDep,
    service: ServiceDep,
    search: Annotated[str, Query(max_length=20)] = "",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[PlayerOut]:
    """Players who can appear in rankings, latest success first."""
    return await service.list_players(search, limit)


@router.patch("/players/{player_id}", status_code=status.HTTP_204_NO_CONTENT)
async def set_player_hidden(
    player_id: UUID, body: PlayerChange, admin: AdminDep, service: ServiceDep
) -> Response:
    """Keep a player's records out of every ranking, or show them again."""
    await service.set_player_hidden(admin, player_id, body.hidden)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/tenants")
async def list_tenants(_admin: AdminDep, service: ServiceDep) -> list[TenantOut]:
    return await service.list_tenants()


@router.post("/tenants", status_code=status.HTTP_201_CREATED)
async def create_tenant(body: NewTenant, admin: AdminDep, service: ServiceDep) -> Response:
    await service.create_tenant(admin, body)
    return Response(status_code=status.HTTP_201_CREATED)


@router.patch("/tenants/{name}", status_code=status.HTTP_204_NO_CONTENT)
async def set_tenant_active(
    name: str, body: TenantChange, admin: AdminDep, service: ServiceDep
) -> Response:
    await service.set_tenant_active(admin, name, body.active)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/keys")
async def list_keys(_admin: AdminDep, service: ServiceDep) -> list[KeyOut]:
    return await service.list_keys()


@router.post("/tenants/{name}/keys", status_code=status.HTTP_201_CREATED)
async def issue_key(name: str, body: NewKey, admin: AdminDep, service: ServiceDep) -> IssuedKeyOut:
    """The key is in this response only; it is never shown again."""
    return await service.issue_key(admin, name, body)


@router.post("/keys/{prefix}/revoke", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_key(prefix: str, admin: AdminDep, service: ServiceDep) -> Response:
    await service.revoke_key(admin, prefix)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/usage")
async def usage(
    _admin: AdminDep, service: ServiceDep, days: Annotated[int, Query(ge=1, le=30)] = 7
) -> UsageReport:
    return await service.usage(days)


@router.get("/audit")
async def audit_log(
    _admin: AdminDep, service: ServiceDep, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[AuditEntryOut]:
    return await service.audit_log(limit)
