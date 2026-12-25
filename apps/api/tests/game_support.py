"""A scripted model and database helpers shared by the game and admin API tests."""

import asyncio
import json
from typing import Any

from sqlalchemy.sql import Executable

from prompt_puzzle.config import Settings
from prompt_puzzle.db.engine import create_engine
from prompt_puzzle.game.admin import ensure_game_tenant, sync_puzzles
from prompt_puzzle.game.content import load_definitions
from prompt_puzzle.providers import ChatRequest, ChatResult, MockProvider, Usage

SECRET = "test-session-secret-0123456789abcdef"  # noqa: S105 - test only
PUZZLES = {p.slug: p for p in load_definitions()}
PASS_VERDICT = json.dumps({"pass": True, "reason": "Faithful summary."})


class Scripted(MockProvider):
    """Answers each puzzle correctly unless told otherwise, and judges with `verdict`."""

    name = "scripted"

    def __init__(self) -> None:
        super().__init__(usage=Usage(prompt_tokens=30, completion_tokens=5))
        self.reply: str | None = None
        self.verdict = PASS_VERDICT
        self.requests: list[ChatRequest] = []
        self.error: Exception | None = None

    async def complete(self, request: ChatRequest) -> ChatResult:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        if request.response_format is not None:
            content = self.verdict
        elif self.reply is not None:
            content = self.reply
        else:
            content = next(
                (p.reference_answers or ["City plants trees."])[0]
                for p in PUZZLES.values()
                if request.messages[-1].content.endswith(p.input)
            )
        return ChatResult(
            content=content,
            model="real-model",
            provider=self.name,
            finish_reason="stop",
            usage=Usage(prompt_tokens=30, completion_tokens=5),
        )


def setup_game(database_url: str) -> None:
    async def run() -> None:
        engine = create_engine(Settings(database_url=database_url))
        try:
            await ensure_game_tenant(engine, "game")
            await sync_puzzles(engine, list(PUZZLES.values()))
        finally:
            await engine.dispose()

    asyncio.run(run())


def query(database_url: str, statement: Executable) -> list[Any]:
    async def run() -> list[Any]:
        engine = create_engine(Settings(database_url=database_url))
        try:
            async with engine.begin() as connection:
                result = await connection.execute(statement)
                return list(result.all()) if result.returns_rows else []
        finally:
            await engine.dispose()

    return asyncio.run(run())
