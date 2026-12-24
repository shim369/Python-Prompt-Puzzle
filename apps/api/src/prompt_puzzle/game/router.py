"""Game HTTP API. Only the Next.js server calls it; browsers never reach it directly."""

import unicodedata
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Cookie, Depends, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator

from prompt_puzzle.config import Settings
from prompt_puzzle.db.models import Player
from prompt_puzzle.game.content import Language
from prompt_puzzle.game.service import MAX_PROMPT_CHARS, GameError, GameService
from prompt_puzzle.game.sessions import COOKIE_NAME, SESSION_LIFETIME, sign_session, verify_session
from prompt_puzzle.scoring.tokens import count_tokens

router = APIRouter(prefix="/game", tags=["game"])


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class NewSession(_In):
    nickname: Annotated[str, Field(max_length=40)]
    # The player confirms they are 18 or older and accept that prompts go to Google's
    # Gemini API, which may use them to improve its products (requirement G-05).
    accept_terms: Literal[True]

    @field_validator("nickname")
    @classmethod
    def _clean(cls, value: str) -> str:
        nickname = " ".join(unicodedata.normalize("NFKC", value).split())
        if not 1 <= len(nickname) <= 20:
            raise ValueError("must be 1 to 20 characters")
        if not all(c.isalnum() or c in " _-." for c in nickname):
            raise ValueError("may contain only letters, digits, spaces and _ - .")
        return nickname


class PromptIn(_In):
    prompt: Annotated[str, Field(min_length=1, max_length=MAX_PROMPT_CHARS)]

    @field_validator("prompt")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value


class SessionOut(BaseModel):
    nickname: str


class PuzzleSummary(BaseModel):
    slug: str
    title: str
    difficulty: int
    scoring: str
    llm_judged: bool
    my_best_tokens: int | None


class PuzzleDetail(BaseModel):
    slug: str
    title: str
    difficulty: int
    scoring: str
    llm_judged: bool
    description: str
    output_format: str
    input: str
    max_prompt_chars: int


class SubmissionOut(BaseModel):
    status: Literal["passed", "failed", "disqualified", "demo"]
    passed: bool
    reason_code: str
    reason: str
    prompt_tokens: int
    attempt: int
    output: str | None
    model: str | None


class RankingEntry(BaseModel):
    rank: int
    nickname: str
    tokens: int
    model: str | None
    attempts: int
    achieved_at: datetime


class TokenCount(BaseModel):
    tokens: int


def _service(request: Request) -> GameService:
    service: GameService = request.app.state.game
    return service


def _secret(request: Request) -> bytes:
    settings: Settings = request.app.state.settings
    if settings.session_secret is None:
        raise GameError(503, "game_not_ready", "The game is not set up yet.")
    return settings.session_secret.get_secret_value().encode()


ServiceDep = Annotated[GameService, Depends(_service)]
LangQuery = Annotated[Language, Query()]


async def _current_player(
    request: Request,
    service: ServiceDep,
    token: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None,
) -> Player | None:
    if token is None:
        return None
    player_id = verify_session(token, request.app.state.clock(), _secret(request))
    return await service.get_player(player_id) if player_id else None


async def _require_player(player: Annotated[Player | None, Depends(_current_player)]) -> Player:
    if player is None:
        raise GameError(401, "no_session", "Choose a nickname to start playing.")
    return player


OptionalPlayer = Annotated[Player | None, Depends(_current_player)]
RequiredPlayer = Annotated[Player, Depends(_require_player)]


@router.post("/session", status_code=status.HTTP_201_CREATED)
async def create_session(
    body: NewSession, request: Request, response: Response, service: ServiceDep
) -> SessionOut:
    """Start an anonymous session. Requires accepting the terms."""
    secret = _secret(request)
    player = await service.create_player(body.nickname)
    settings: Settings = request.app.state.settings
    response.set_cookie(
        COOKIE_NAME,
        sign_session(player.id, request.app.state.clock(), secret),
        max_age=int(SESSION_LIFETIME.total_seconds()),
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="lax",
    )
    return SessionOut(nickname=player.nickname)


@router.get("/session")
async def get_session(player: RequiredPlayer) -> SessionOut:
    return SessionOut(nickname=player.nickname)


@router.get("/puzzles")
async def list_puzzles(
    service: ServiceDep, player: OptionalPlayer, lang: LangQuery = "en"
) -> list[PuzzleSummary]:
    rows = await service.list_puzzles(lang, player.id if player else None)
    return [PuzzleSummary.model_validate(row) for row in rows]


@router.get("/puzzles/{slug}")
async def get_puzzle(slug: str, service: ServiceDep, lang: LangQuery = "en") -> PuzzleDetail:
    return PuzzleDetail.model_validate(await service.get_puzzle(slug, lang))


@router.post("/puzzles/{slug}/submissions")
async def submit(
    slug: str, body: PromptIn, service: ServiceDep, player: RequiredPlayer
) -> SubmissionOut:
    """Run the prompt and score it. `demo` means the model was resting: nothing is ranked."""
    outcome = await service.submit(player, slug, body.prompt)
    return SubmissionOut(
        status=outcome.status,
        passed=outcome.passed,
        reason_code=outcome.reason_code,
        reason=outcome.reason,
        prompt_tokens=outcome.prompt_tokens,
        attempt=outcome.attempt,
        output=outcome.output,
        model=outcome.model,
    )


@router.get("/puzzles/{slug}/ranking")
async def ranking(slug: str, service: ServiceDep) -> list[RankingEntry]:
    """Top 20. Prompts are never shown: they would give the answers away."""
    return [RankingEntry.model_validate(row) for row in await service.ranking(slug)]


@router.post("/tokens")
async def tokens(body: PromptIn) -> TokenCount:
    """The score a prompt would get, for the live counter in the editor (G-06)."""
    return TokenCount(tokens=count_tokens(body.prompt))
