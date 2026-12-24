"""Syncing puzzle definitions into the database, and setting up the game's tenant."""

import contextlib
import secrets
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from prompt_puzzle.db.models import ApiKey, PromptVersion, Puzzle, Tenant
from prompt_puzzle.game.content import PuzzleDefinition
from prompt_puzzle.gateway import admin as gateway_admin
from prompt_puzzle.gateway.keys import DISPLAY_PREFIX_LENGTH, generate_api_key, hash_api_key

GAME_KEY_NAME = "game-internal"


@dataclass(frozen=True)
class SyncReport:
    created: int
    updated: int
    new_judge_versions: int


async def ensure_game_tenant(engine: AsyncEngine, tenant: str) -> bool:
    """Create the game's tenant and internal key. True if anything was created.

    The game calls the gateway in-process, so its key is never used as a secret: the
    plaintext is thrown away and only the hash is stored. Limits are generous because the
    upstream quota, not the tenant, decides when demo mode starts.
    """
    with contextlib.suppress(gateway_admin.AdminError):
        await gateway_admin.create_tenant(
            engine, tenant, requests_per_minute=600, tokens_per_day=100_000_000
        )
    async with async_sessionmaker(engine).begin() as session:
        tenant_id = await session.scalar(select(Tenant.id).where(Tenant.name == tenant))
        exists = await session.scalar(
            select(ApiKey.id).where(ApiKey.tenant_id == tenant_id, ApiKey.name == GAME_KEY_NAME)
        )
        if exists:
            return False
        key = generate_api_key()
        session.add(
            ApiKey(
                tenant_id=tenant_id,
                name=GAME_KEY_NAME,
                prefix=key[:DISPLAY_PREFIX_LENGTH],
                key_hash=hash_api_key(secrets.token_hex(32) + key),
                requests_per_minute=600,
            )
        )
    return True


async def sync_puzzles(engine: AsyncEngine, definitions: list[PuzzleDefinition]) -> SyncReport:
    """Insert or update puzzles by slug. A changed judge prompt becomes a new version."""
    created = updated = versions = 0
    async with async_sessionmaker(engine).begin() as session:
        for definition in definitions:
            puzzle = await session.scalar(select(Puzzle).where(Puzzle.slug == definition.slug))
            if puzzle is None:
                puzzle = Puzzle(slug=definition.slug)
                session.add(puzzle)
                created += 1
            else:
                updated += 1
            puzzle.difficulty = definition.difficulty
            puzzle.sort_order = definition.sort_order
            puzzle.published = definition.published
            puzzle.input_text = definition.input
            puzzle.max_tokens = definition.max_tokens
            puzzle.runs = definition.run_count
            puzzle.llm_judged = definition.judge_prompt is not None
            puzzle.rule = definition.rule.model_dump(mode="json", by_alias=True)
            puzzle.reference_answers = definition.reference_answers
            puzzle.texts = {lang: text.model_dump() for lang, text in definition.texts.items()}
            puzzle.updated_at = func.now()
            await session.flush()
            if definition.judge_prompt is not None:
                versions += await _add_judge_version(session, puzzle, definition.judge_prompt)
    return SyncReport(created=created, updated=updated, new_judge_versions=versions)


async def _add_judge_version(session: AsyncSession, puzzle: Puzzle, body: str) -> int:
    latest = await session.scalar(
        select(PromptVersion)
        .where(PromptVersion.puzzle_id == puzzle.id, PromptVersion.kind == "judge")
        .order_by(PromptVersion.version.desc())
        .limit(1)
    )
    if latest is not None and latest.body == body.strip():
        return 0
    session.add(
        PromptVersion(
            puzzle_id=puzzle.id,
            kind="judge",
            version=(latest.version + 1) if latest else 1,
            body=body.strip(),
        )
    )
    return 1
