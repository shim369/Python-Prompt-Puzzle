"""Puzzles in the database, and setting up the game's tenant.

The database is the source of truth for puzzles. puzzles.toml only seeds puzzles that do not
exist yet, unless `overwrite` is set. System and judge prompts are versioned: a changed text
becomes a new version, and the highest version is the one in use.
"""

import contextlib
import secrets
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from prompt_puzzle.db.models import ApiKey, PromptVersion, Puzzle, Tenant
from prompt_puzzle.game.content import PuzzleDefinition
from prompt_puzzle.gateway import admin as gateway_admin
from prompt_puzzle.gateway.keys import DISPLAY_PREFIX_LENGTH, generate_api_key, hash_api_key

GAME_KEY_NAME = "game-internal"

PromptKind = Literal["system", "judge"]
PROMPT_KINDS: tuple[PromptKind, ...] = ("system", "judge")


@dataclass(frozen=True)
class SyncReport:
    created: int
    updated: int
    skipped: int
    new_prompt_versions: int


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


async def sync_puzzles(
    engine: AsyncEngine, definitions: list[PuzzleDefinition], *, overwrite: bool = False
) -> SyncReport:
    """Add puzzles that are missing. Existing ones are left alone unless `overwrite`."""
    created = updated = skipped = versions = 0
    async with async_sessionmaker(engine).begin() as session:
        for definition in definitions:
            puzzle = await session.scalar(select(Puzzle).where(Puzzle.slug == definition.slug))
            if puzzle is None:
                puzzle = Puzzle(slug=definition.slug)
                session.add(puzzle)
                created += 1
            elif overwrite:
                updated += 1
            else:
                skipped += 1
                continue
            versions += await write_puzzle(session, puzzle, definition, operator=None)
    return SyncReport(
        created=created, updated=updated, skipped=skipped, new_prompt_versions=versions
    )


async def write_puzzle(
    session: AsyncSession, puzzle: Puzzle, definition: PuzzleDefinition, *, operator: str | None
) -> int:
    """Copy a definition onto a puzzle row. Returns the number of new prompt versions."""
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
    added = 0
    # An unset system prompt is stored as an empty version, but only to replace an earlier one.
    system = definition.system_prompt or ""
    latest_system = await latest_prompt(session, puzzle, "system")
    if system or latest_system is not None:
        added += await add_prompt_version(session, puzzle, "system", system, operator=operator)
    # An unset judge prompt turns grading off and keeps the history for later.
    if definition.judge_prompt is not None:
        added += await add_prompt_version(
            session, puzzle, "judge", definition.judge_prompt, operator=operator
        )
    return added


async def latest_prompt(
    session: AsyncSession, puzzle: Puzzle, kind: PromptKind
) -> PromptVersion | None:
    return await session.scalar(
        select(PromptVersion)
        .where(PromptVersion.puzzle_id == puzzle.id, PromptVersion.kind == kind)
        .order_by(PromptVersion.version.desc())
        .limit(1)
    )


async def add_prompt_version(
    session: AsyncSession, puzzle: Puzzle, kind: PromptKind, body: str, *, operator: str | None
) -> int:
    """Add `body` as the next version, unless it is already the one in use. Returns 0 or 1."""
    body = body.strip()
    latest = await latest_prompt(session, puzzle, kind)
    if latest is not None and latest.body == body:
        return 0
    session.add(
        PromptVersion(
            puzzle_id=puzzle.id,
            kind=kind,
            version=(latest.version + 1) if latest else 1,
            body=body,
            created_by=operator,
        )
    )
    await session.flush()
    return 1


async def read_definition(session: AsyncSession, puzzle: Puzzle) -> PuzzleDefinition:
    """The puzzle as a definition, with the prompts in use."""
    system = await latest_prompt(session, puzzle, "system")
    judge = await latest_prompt(session, puzzle, "judge") if puzzle.llm_judged else None
    default_runs = 2 if puzzle.llm_judged else 1
    return PuzzleDefinition.model_validate(
        {
            "slug": puzzle.slug,
            "difficulty": puzzle.difficulty,
            "sort_order": puzzle.sort_order,
            "published": puzzle.published,
            "input": puzzle.input_text,
            "max_tokens": puzzle.max_tokens,
            "rule": puzzle.rule,
            "reference_answers": puzzle.reference_answers,
            "system_prompt": (system.body or None) if system else None,
            "judge_prompt": judge.body if judge else None,
            "runs": None if puzzle.runs == default_runs else puzzle.runs,
            "texts": puzzle.texts,
        }
    )


async def export_definitions(engine: AsyncEngine) -> list[PuzzleDefinition]:
    async with async_sessionmaker(engine)() as session:
        puzzles = (
            await session.scalars(select(Puzzle).order_by(Puzzle.sort_order, Puzzle.slug))
        ).all()
        return [await read_definition(session, puzzle) for puzzle in puzzles]
