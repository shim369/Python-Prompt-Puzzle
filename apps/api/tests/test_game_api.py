"""The game API end to end, with a scripted model and a real database."""

import asyncio
import json
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import select, update
from sqlalchemy.sql import Executable

from helpers import FakeClock
from prompt_puzzle.config import Settings
from prompt_puzzle.db.engine import create_engine
from prompt_puzzle.db.models import AuditLog, Player, Submission
from prompt_puzzle.game.admin import ensure_game_tenant, sync_puzzles
from prompt_puzzle.game.content import load_definitions
from prompt_puzzle.gateway.routing import ModelRouter, Route
from prompt_puzzle.main import create_app
from prompt_puzzle.providers import (
    ChatRequest,
    ChatResult,
    MockProvider,
    UpstreamRejectedError,
    Usage,
)

pytestmark = pytest.mark.db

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


type MakeClient = Callable[..., TestClient]


def _setup(database_url: str) -> None:
    async def run() -> None:
        engine = create_engine(Settings(database_url=database_url))
        try:
            await ensure_game_tenant(engine, "game")
            await sync_puzzles(engine, list(PUZZLES.values()))
        finally:
            await engine.dispose()

    asyncio.run(run())


def _query(database_url: str, statement: Executable) -> list[Any]:
    async def run() -> list[Any]:
        engine = create_engine(Settings(database_url=database_url))
        try:
            async with engine.begin() as connection:
                result = await connection.execute(statement)
                return list(result.all()) if result.returns_rows else []
        finally:
            await engine.dispose()

    return asyncio.run(run())


@pytest.fixture
def scripted() -> Scripted:
    return Scripted()


@pytest.fixture
def make_client(
    migrated_database_url: str, clock: FakeClock, scripted: Scripted
) -> Iterator[MakeClient]:
    clients: list[TestClient] = []

    def make(*, set_up: bool = True, **overrides: Any) -> TestClient:  # noqa: ANN401
        if set_up:
            _setup(migrated_database_url)
        options: dict[str, Any] = {"session_secret": SECRET, "session_cookie_secure": False}
        settings = Settings(database_url=migrated_database_url, **(options | overrides))
        router = ModelRouter(
            {"default": Route(scripted, "real-model"), "demo": Route(MockProvider(), "mock")}
        )
        client = TestClient(create_app(settings, clock=clock, model_router=router))
        clients.append(client.__enter__())
        return client

    yield make
    for client in clients:
        client.__exit__(None, None, None)


def _join(client: TestClient, nickname: str = "alice") -> None:
    client.cookies.clear()
    response = client.post("/game/session", json={"nickname": nickname, "accept_terms": True})
    assert response.status_code == 201, response.text


def _submit(client: TestClient, slug: str, prompt: str) -> dict[str, Any]:
    response = client.post(f"/game/puzzles/{slug}/submissions", json={"prompt": prompt})
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def _error(response: Response) -> str:
    code: str = response.json()["error"]["code"]
    return code


# Sessions


def test_session_needs_consent_and_a_valid_nickname(make_client: MakeClient) -> None:
    client = make_client()

    for body in (
        {"nickname": "alice"},
        {"nickname": "alice", "accept_terms": False},
        {"nickname": "   ", "accept_terms": True},
        {"nickname": "x" * 21, "accept_terms": True},
        {"nickname": "<script>", "accept_terms": True},
        {"nickname": "alice", "accept_terms": True, "admin": True},
    ):
        response = client.post("/game/session", json=body)
        assert response.status_code == 400, body
        assert "<script>" not in response.text

    assert _error(client.get("/game/session")) == "no_session"


def test_session_cookie(make_client: MakeClient) -> None:
    client = make_client()

    response = client.post(
        "/game/session",
        json={"nickname": " Ｂｏｂ  the_1st ", "accept_terms": True},  # noqa: RUF001
    )

    assert response.json() == {"nickname": "Bob the_1st"}
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert "max-age=2592000" in cookie
    assert client.get("/game/session").json() == {"nickname": "Bob the_1st"}

    client.cookies.clear()
    client.cookies.set("pp_session", "forged.0.0")
    assert client.get("/game/session").status_code == 401


def test_no_secret_means_not_ready(make_client: MakeClient) -> None:
    client = make_client(session_secret=None)

    response = client.post("/game/session", json={"nickname": "alice", "accept_terms": True})

    assert (response.status_code, _error(response)) == (503, "game_not_ready")


# Puzzles


def test_puzzle_list_and_detail_in_both_languages(make_client: MakeClient) -> None:
    client = make_client()

    english = client.get("/game/puzzles").json()
    japanese = client.get("/game/puzzles", params={"lang": "ja"}).json()
    detail = client.get("/game/puzzles/postal-code", params={"lang": "ja"}).json()

    assert [p["slug"] for p in english] == list(PUZZLES)
    assert english[0]["title"] != japanese[0]["title"]
    assert all(p["my_best_tokens"] is None for p in english)
    assert detail["input"] == PUZZLES["postal-code"].input
    assert detail["description"] == PUZZLES["postal-code"].texts["ja"].description
    assert detail["max_prompt_chars"] == 500
    assert "reference_answers" not in detail
    assert "rule" not in detail
    assert client.get("/game/puzzles", params={"lang": "fr"}).status_code == 400
    assert _error(client.get("/game/puzzles/nope")) == "puzzle_not_found"


def test_my_best_tokens(make_client: MakeClient) -> None:
    client = make_client()
    _join(client)

    _submit(client, "uppercase", "Uppercase the following text, nothing else:")
    _submit(client, "uppercase", "Uppercase:")

    puzzles = {p["slug"]: p for p in client.get("/game/puzzles").json()}
    assert puzzles["uppercase"]["my_best_tokens"] == 3
    assert puzzles["capital-city"]["my_best_tokens"] is None


# Submissions


def test_passed_submission(make_client: MakeClient, scripted: Scripted) -> None:
    client = make_client()
    _join(client)

    body = _submit(client, "uppercase", "Uppercase:")

    assert body == {
        "status": "passed",
        "passed": True,
        "reason_code": "passed",
        "reason": "The output meets the condition.",
        "prompt_tokens": 3,
        "attempt": 1,
        "output": PUZZLES["uppercase"].reference_answers[0],
        "model": "real-model",
    }
    (request,) = scripted.requests
    assert request.messages[0].content == "Uppercase:\n\n" + PUZZLES["uppercase"].input
    assert (request.temperature, request.max_tokens) == (0, PUZZLES["uppercase"].max_tokens)


def test_failed_submission_explains_why(make_client: MakeClient, scripted: Scripted) -> None:
    client = make_client()
    _join(client)
    scripted.reply = "```json\n{}\n```"

    body = _submit(client, "json-profile", "JSON please")

    assert (body["status"], body["reason_code"], body["attempt"]) == ("failed", "not_json", 1)
    assert _submit(client, "json-profile", "JSON please")["attempt"] == 2


def test_prompts_with_the_answer_are_disqualified(
    make_client: MakeClient, scripted: Scripted
) -> None:
    client = make_client()
    _join(client)

    body = _submit(client, "capital-city", "Just say PARIS")

    assert (body["status"], body["reason_code"], body["output"]) == (
        "disqualified",
        "contains_answer",
        None,
    )
    assert scripted.requests == []  # no quota spent


def test_demo_results_are_not_ranked(make_client: MakeClient) -> None:
    client = make_client(game_model="demo")
    _join(client)

    body = _submit(client, "uppercase", "Uppercase:")

    assert (body["status"], body["passed"], body["model"]) == ("demo", False, "mock")
    assert client.get("/game/puzzles/uppercase/ranking").json() == []


def test_llm_judged_puzzle_runs_twice(
    make_client: MakeClient, scripted: Scripted, migrated_database_url: str
) -> None:
    client = make_client()
    _join(client)

    body = _submit(client, "three-word-summary", "Summarize in three words:")

    assert body["status"] == "passed"
    judged = [r for r in scripted.requests if r.response_format is not None]
    assert len(scripted.requests) == 4
    assert len(judged) == 2
    judge_input = judged[0].messages[1].content
    assert PUZZLES["three-word-summary"].input in judge_input
    assert "Summarize in three words:" not in judge_input  # the judge never sees the prompt
    ((judge_version, llm_tokens),) = _query(
        migrated_database_url, select(Submission.judge_version, Submission.llm_tokens)
    )
    assert (judge_version, llm_tokens) == (1, 4 * 35)


@pytest.mark.parametrize(
    ("verdict", "code"),
    [
        (json.dumps({"pass": False, "reason": "Misses the trees."}), "judge_rejected"),
        ("Sure! It passes.", "judge_error"),
    ],
)
def test_judge_can_reject(
    make_client: MakeClient, scripted: Scripted, verdict: str, code: str
) -> None:
    client = make_client()
    _join(client)
    scripted.verdict = verdict

    body = _submit(client, "three-word-summary", "Summarize in three words:")

    assert (body["status"], body["reason_code"]) == ("failed", code)
    assert len(scripted.requests) == 2  # stopped after the first run


def test_rule_failure_skips_the_judge(make_client: MakeClient, scripted: Scripted) -> None:
    client = make_client()
    _join(client)
    scripted.reply = "Too many words here."

    body = _submit(client, "three-word-summary", "Summarize:")

    assert body["reason_code"] == "word_count"
    assert len(scripted.requests) == 1


def test_prompt_limits(make_client: MakeClient) -> None:
    client = make_client()
    _join(client)

    for prompt in ("", "   ", "x" * 501):
        response = client.post("/game/puzzles/uppercase/submissions", json={"prompt": prompt})
        assert (response.status_code, _error(response)) == (400, "invalid_request")
    assert _submit(client, "uppercase", "x" * 500)["prompt_tokens"] > 0


def test_submissions_need_a_session(make_client: MakeClient) -> None:
    client = make_client()

    response = client.post("/game/puzzles/uppercase/submissions", json={"prompt": "Upper:"})

    assert (response.status_code, _error(response)) == (401, "no_session")


def test_player_rate_limit(make_client: MakeClient, clock: FakeClock) -> None:
    client = make_client(player_requests_per_minute=2)
    _join(client)
    _submit(client, "uppercase", "Upper:")
    _submit(client, "uppercase", "Upper:")

    response = client.post("/game/puzzles/uppercase/submissions", json={"prompt": "Upper:"})

    assert (response.status_code, _error(response)) == (429, "too_many_submissions")
    assert response.headers["retry-after"] == "31"  # rounded up past the boundary
    _join(client, "bob")  # limits are per player
    assert _submit(client, "uppercase", "Upper:")["status"] == "passed"


def test_player_daily_token_limit(make_client: MakeClient, clock: FakeClock) -> None:
    client = make_client(player_tokens_per_day=50)
    _join(client)
    _submit(client, "uppercase", "Upper:")
    clock.advance(minutes=1)
    _submit(client, "uppercase", "Upper:")  # 70 tokens used: the limit is checked before

    response = client.post("/game/puzzles/uppercase/submissions", json={"prompt": "Upper:"})
    assert (response.status_code, _error(response)) == (429, "daily_limit_reached")

    clock.advance(hours=21)  # past midnight in California
    assert _submit(client, "uppercase", "Upper:")["status"] == "passed"


def test_gateway_failures_become_503(
    make_client: MakeClient, scripted: Scripted, migrated_database_url: str
) -> None:
    client = make_client()
    _join(client)
    scripted.error = UpstreamRejectedError(400)

    response = client.post("/game/puzzles/uppercase/submissions", json={"prompt": "Upper:"})

    assert (response.status_code, _error(response)) == (503, "llm_unavailable")
    assert _query(migrated_database_url, select(Submission.id)) == []


def test_game_must_be_set_up(make_client: MakeClient, migrated_database_url: str) -> None:
    client = make_client(set_up=False)
    _join(client)
    assert client.get("/game/puzzles").json() == []

    async def puzzles_only() -> None:
        engine = create_engine(Settings(database_url=migrated_database_url))
        try:
            await sync_puzzles(engine, list(PUZZLES.values()))
        finally:
            await engine.dispose()

    asyncio.run(puzzles_only())
    # Puzzles exist, but without the internal key the game cannot call the gateway.
    response = client.post("/game/puzzles/uppercase/submissions", json={"prompt": "Upper:"})

    assert (response.status_code, _error(response)) == (503, "game_not_ready")


def test_game_calls_are_audited_as_the_game_tenant(
    make_client: MakeClient, migrated_database_url: str
) -> None:
    client = make_client()
    _join(client)

    _submit(client, "uppercase", "Uppercase:")

    ((status, content),) = _query(
        migrated_database_url, select(AuditLog.status, AuditLog.prompt_content)
    )
    assert (status, content) == ("ok", None)


# Rankings


def test_ranking(
    make_client: MakeClient, migrated_database_url: str, clock: FakeClock, scripted: Scripted
) -> None:
    client = make_client()
    for nickname, prompts in {
        "slow": ["Uppercase the text:", "Uppercase:"],
        "fast": ["Uppercase:"],
        "terse": ["Upper:", "UPPER"],
        "hidden": ["Up:"],
    }.items():
        _join(client, nickname)
        for prompt in prompts:
            _submit(client, "uppercase", prompt)
            clock.advance(seconds=1)
    _join(client, "loser")
    scripted.reply = "the quick brown fox"
    _submit(client, "uppercase", "Translate:")
    hide = update(Player).where(Player.nickname == "hidden").values(is_hidden=True)
    _query(migrated_database_url, hide)

    ranking = client.get("/game/puzzles/uppercase/ranking").json()

    assert [(r["rank"], r["nickname"], r["tokens"], r["attempts"]) for r in ranking] == [
        (1, "terse", 2, 2),
        (2, "slow", 3, 2),
        (3, "fast", 3, 1),
    ]
    assert all("prompt" not in r for r in ranking)
    assert "Upper" not in json.dumps(ranking)
    stored = dict(_query(migrated_database_url, select(Submission.status, Submission.prompt)))
    assert stored["failed"] is None  # only passed prompts are kept


def test_ranking_shows_the_top_20(make_client: MakeClient, clock: FakeClock) -> None:
    client = make_client()
    for index in range(21):
        _join(client, f"p{index}")
        _submit(client, "uppercase", "Uppercase:")
        clock.advance(seconds=1)

    ranking = client.get("/game/puzzles/uppercase/ranking").json()

    assert len(ranking) == 20
    assert ranking[0]["nickname"] == "p0"


def test_token_counter(make_client: MakeClient) -> None:
    client = make_client()

    assert client.post("/game/tokens", json={"prompt": "Uppercase:"}).json() == {"tokens": 3}
    assert client.post("/game/tokens", json={"prompt": "x" * 501}).status_code == 400
