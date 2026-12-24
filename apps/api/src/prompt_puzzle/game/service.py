"""Game rules: sessions, puzzles, submissions and rankings.

Every LLM call goes through GatewayService as the game's own tenant, so the gateway's rate
limits, quotas, demo mode and audit log apply to the game exactly as to any other client.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import structlog
from pydantic import TypeAdapter
from sqlalchemy import and_, func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from prompt_puzzle.clock import Clock
from prompt_puzzle.db.models import Player, PromptVersion, Puzzle, Submission
from prompt_puzzle.game.admin import GAME_KEY_NAME
from prompt_puzzle.game.content import Language
from prompt_puzzle.gateway.errors import GatewayError
from prompt_puzzle.gateway.keys import Principal, load_principal
from prompt_puzzle.gateway.limits import (
    Limit,
    day_start,
    minute_start,
    seconds_until_next_minute,
    try_hit_all,
)
from prompt_puzzle.gateway.service import GatewayService
from prompt_puzzle.providers import ChatMessage, ChatRequest, ChatResult
from prompt_puzzle.scoring.cheat import contains_answer
from prompt_puzzle.scoring.judge import build_judge_request, parse_judge_reply
from prompt_puzzle.scoring.rules import Rule, Verdict, check
from prompt_puzzle.scoring.tokens import count_tokens

logger = structlog.stdlib.get_logger(__name__)

MAX_PROMPT_CHARS = 500
MAX_OUTPUT_CHARS = 2_000
RANKING_SIZE = 20
DEMO_PROVIDER = "mock"

_RULE = TypeAdapter[Rule](Rule)


class GameError(GatewayError):
    """Game errors share the gateway's error format, but never its internal wording."""

    def __init__(
        self, status_code: int, code: str, message: str, headers: dict[str, str] | None = None
    ) -> None:
        super().__init__(
            status_code,
            "invalid_request_error" if status_code < 500 else "api_error",
            code,
            message,
            headers,
        )


def _unavailable() -> GameError:
    return GameError(503, "llm_unavailable", "The model is busy. Please try again shortly.")


@dataclass(frozen=True)
class GameLimits:
    model: str
    judge_model: str
    player_requests_per_minute: int
    player_tokens_per_day: int
    tenant: str


@dataclass(frozen=True)
class Outcome:
    status: str
    reason_code: str
    reason: str
    prompt_tokens: int
    attempt: int
    output: str | None
    model: str | None

    @property
    def passed(self) -> bool:
        return self.status == "passed"


def compose_prompt(prompt: str, puzzle_input: str) -> str:
    """What the model sees: the player's prompt, a blank line, then the puzzle's input."""
    return f"{prompt}\n\n{puzzle_input}" if puzzle_input else prompt


class GameService:
    def __init__(
        self, engine: AsyncEngine, gateway: GatewayService, limits: GameLimits, clock: Clock
    ) -> None:
        self._engine = engine
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)
        self._gateway = gateway
        self._limits = limits
        self._clock = clock
        self._principal: Principal | None = None

    # Players

    async def create_player(self, nickname: str) -> Player:
        player = Player(nickname=nickname, consented_at=self._clock())
        async with self._sessions.begin() as session:
            session.add(player)
        return player

    async def get_player(self, player_id: UUID) -> Player | None:
        async with self._sessions() as session:
            return await session.get(Player, player_id)

    # Puzzles

    async def list_puzzles(self, lang: Language, player_id: UUID | None) -> list[dict[str, Any]]:
        best = (
            select(Submission.puzzle_id, func.min(Submission.prompt_tokens).label("tokens"))
            .where(Submission.player_id == player_id, Submission.status == "passed")
            .group_by(Submission.puzzle_id)
            .subquery()
        )
        statement = (
            select(Puzzle, best.c.tokens)
            .outerjoin(best, best.c.puzzle_id == Puzzle.id)
            .where(Puzzle.published.is_(True))
            .order_by(Puzzle.sort_order)
        )
        async with self._sessions() as session:
            rows = (await session.execute(statement)).all()
        return [_summary(puzzle, lang) | {"my_best_tokens": tokens} for puzzle, tokens in rows]

    async def get_puzzle(self, slug: str, lang: Language) -> dict[str, Any]:
        puzzle = await self._published(slug)
        text = puzzle.texts[lang]
        return _summary(puzzle, lang) | {
            "description": text["description"],
            "output_format": text["output_format"],
            "input": puzzle.input_text,
            "max_prompt_chars": MAX_PROMPT_CHARS,
        }

    async def ranking(self, slug: str) -> list[dict[str, Any]]:
        """Each player's best passed submission: fewest tokens, then earliest."""
        puzzle = await self._published(slug)
        attempts = (
            select(Submission.player_id, func.count().label("attempts"))
            .where(Submission.puzzle_id == puzzle.id)
            .group_by(Submission.player_id)
            .subquery()
        )
        best = (
            select(Submission)
            .join(Player, Player.id == Submission.player_id)
            .where(
                Submission.puzzle_id == puzzle.id,
                Submission.status == "passed",
                Player.is_hidden.is_(False),
            )
            .ext(distinct_on(Submission.player_id))
            .order_by(Submission.player_id, Submission.prompt_tokens, Submission.created_at)
            .subquery()
        )
        statement = (
            select(
                Player.nickname,
                best.c.prompt_tokens,
                best.c.model,
                best.c.created_at,
                attempts.c.attempts,
            )
            .join(Player, Player.id == best.c.player_id)
            .join(attempts, attempts.c.player_id == best.c.player_id)
            .order_by(best.c.prompt_tokens, best.c.created_at)
            .limit(RANKING_SIZE)
        )
        async with self._engine.connect() as connection:
            rows = (await connection.execute(statement)).all()
        return [
            {
                "rank": rank,
                "nickname": nickname,
                "tokens": tokens,
                "model": model,
                "achieved_at": at,
                "attempts": count,
            }
            for rank, (nickname, tokens, model, at, count) in enumerate(rows, start=1)
        ]

    # Submissions

    async def submit(self, player: Player, slug: str, prompt: str) -> Outcome:
        puzzle = await self._published(slug)
        now = self._clock()
        tokens = count_tokens(prompt)
        attempt = await self._next_attempt(player.id, puzzle.id)
        base = {"prompt_tokens": tokens, "attempt": attempt}

        if contains_answer(prompt, puzzle.reference_answers):
            outcome = Outcome(
                "disqualified",
                "contains_answer",
                "The prompt contains the answer.",
                output=None,
                model=None,
                **base,
            )
            await self._record(
                player, puzzle, outcome, prompt, now, llm_tokens=0, judge_version=None
            )
            return outcome

        await self._check_player_limits(player.id, now)
        principal = await self._game_principal()
        rule = _RULE.validate_python(puzzle.rule)
        judge = await self._judge_prompt(puzzle.id) if puzzle.llm_judged else None
        if puzzle.llm_judged and judge is None:
            logger.error("judge_prompt_missing", puzzle=slug)
            raise GameError(503, "game_not_ready", "The game is not set up yet.")

        llm_tokens = 0
        verdict: Verdict | None = None
        result: ChatResult | None = None
        for _ in range(puzzle.runs):
            result = await self._call(principal, self._generation_request(puzzle, prompt))
            llm_tokens += result.usage.total_tokens
            if result.provider == DEMO_PROVIDER:
                break
            verdict = check(rule, result.content)
            if verdict.passed and judge is not None:
                judged = await self._call(
                    principal,
                    build_judge_request(
                        self._limits.judge_model, judge.body, puzzle.input_text, result.content
                    ),
                )
                llm_tokens += judged.usage.total_tokens
                if judged.provider == DEMO_PROVIDER:
                    result = judged
                    break
                verdict = _judge_verdict(judged.content)
            if not verdict.passed:
                break  # every run must pass, so stop spending quota

        assert result is not None  # noqa: S101 - runs is at least 1
        if result.provider == DEMO_PROVIDER:
            outcome = Outcome(
                "demo",
                "demo_mode",
                "Demo mode: the model is resting, so this attempt is not scored.",
                output=result.content,
                model=result.model,
                **base,
            )
        else:
            assert verdict is not None  # noqa: S101
            outcome = Outcome(
                "passed" if verdict.passed else "failed",
                verdict.code,
                verdict.reason,
                output=result.content[:MAX_OUTPUT_CHARS],
                model=result.model,
                **base,
            )
        await self._record(
            player,
            puzzle,
            outcome,
            prompt,
            now,
            llm_tokens=llm_tokens,
            judge_version=judge.version if judge else None,
        )
        logger.info(
            "submission",
            puzzle=slug,
            status=outcome.status,
            prompt_tokens=tokens,
            llm_tokens=llm_tokens,
        )
        return outcome

    # Internals

    async def _published(self, slug: str) -> Puzzle:
        async with self._sessions() as session:
            puzzle = await session.scalar(
                select(Puzzle).where(Puzzle.slug == slug, Puzzle.published.is_(True))
            )
        if puzzle is None:
            raise GameError(404, "puzzle_not_found", "No such puzzle.")
        return puzzle

    async def _judge_prompt(self, puzzle_id: UUID) -> PromptVersion | None:
        async with self._sessions() as session:
            return await session.scalar(
                select(PromptVersion)
                .where(PromptVersion.puzzle_id == puzzle_id, PromptVersion.kind == "judge")
                .order_by(PromptVersion.version.desc())
                .limit(1)
            )

    def _generation_request(self, puzzle: Puzzle, prompt: str) -> ChatRequest:
        return ChatRequest(
            model=self._limits.model,
            messages=(ChatMessage(role="user", content=compose_prompt(prompt, puzzle.input_text)),),
            temperature=0,
            max_tokens=puzzle.max_tokens,
        )

    async def _call(self, principal: Principal, request: ChatRequest) -> ChatResult:
        try:
            return await self._gateway.complete(principal, request)
        except GatewayError as error:
            # Busy tenant, quota, upstream failure or a missing model route.
            logger.warning("game_llm_call_failed", code=error.code, status=error.status_code)
            raise _unavailable() from None

    async def _game_principal(self) -> Principal:
        if self._principal is None:
            self._principal = await load_principal(self._engine, self._limits.tenant, GAME_KEY_NAME)
        if self._principal is None:
            logger.error("game_not_set_up", tenant=self._limits.tenant)
            raise GameError(503, "game_not_ready", "The game is not set up yet.")
        return self._principal

    async def _next_attempt(self, player_id: UUID, puzzle_id: UUID) -> int:
        async with self._engine.connect() as connection:
            count = await connection.scalar(
                select(func.count())
                .select_from(Submission)
                .where(and_(Submission.player_id == player_id, Submission.puzzle_id == puzzle_id))
            )
        return int(count or 0) + 1

    async def _check_player_limits(self, player_id: UUID, now: datetime) -> None:
        limit = Limit(
            f"player:{player_id}", minute_start(now), self._limits.player_requests_per_minute
        )
        if not await try_hit_all(self._engine, [limit]):
            raise GameError(
                429,
                "too_many_submissions",
                "Too many submissions. Wait a minute and try again.",
                headers={"Retry-After": str(seconds_until_next_minute(now))},
            )
        async with self._engine.connect() as connection:
            used = await connection.scalar(
                select(func.coalesce(func.sum(Submission.llm_tokens), 0)).where(
                    Submission.player_id == player_id, Submission.created_at >= day_start(now)
                )
            )
        if int(used or 0) >= self._limits.player_tokens_per_day:
            raise GameError(
                429, "daily_limit_reached", "You have reached today's limit. Come back tomorrow."
            )

    async def _record(
        self,
        player: Player,
        puzzle: Puzzle,
        outcome: Outcome,
        prompt: str,
        now: datetime,
        *,
        llm_tokens: int,
        judge_version: int | None,
    ) -> None:
        async with self._sessions.begin() as session:
            session.add(
                Submission(
                    created_at=now,
                    player_id=player.id,
                    puzzle_id=puzzle.id,
                    attempt=outcome.attempt,
                    status=outcome.status,
                    reason_code=outcome.reason_code,
                    reason=outcome.reason[:300],
                    prompt_tokens=outcome.prompt_tokens,
                    # Only rankings need prompts, and only passed ones are ranked.
                    prompt=prompt if outcome.passed else None,
                    model=outcome.model,
                    judge_version=judge_version,
                    llm_tokens=llm_tokens,
                )
            )


def _summary(puzzle: Puzzle, lang: Language) -> dict[str, Any]:
    return {
        "slug": puzzle.slug,
        "title": puzzle.texts[lang]["title"],
        "difficulty": puzzle.difficulty,
        "scoring": puzzle.rule["type"],
        "llm_judged": puzzle.llm_judged,
    }


def _judge_verdict(content: str) -> Verdict:
    reply = parse_judge_reply(content)
    if reply is None:
        return Verdict(
            False, "judge_error", "The grader gave an unreadable answer. Please try again."
        )
    return Verdict(reply.passed, "passed" if reply.passed else "judge_rejected", reply.reason)
