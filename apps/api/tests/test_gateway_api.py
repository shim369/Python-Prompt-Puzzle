"""The OpenAI-compatible API end to end, with mock providers and a real database."""

import asyncio
import json
from collections.abc import AsyncGenerator, Callable, Iterator
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from helpers import FakeClock, make_tenant_key
from prompt_puzzle.config import Settings
from prompt_puzzle.db.engine import create_engine
from prompt_puzzle.db.models import AuditLog
from prompt_puzzle.gateway import admin
from prompt_puzzle.gateway.routing import ModelRouter, Route
from prompt_puzzle.main import create_app
from prompt_puzzle.providers import (
    ChatChunk,
    ChatRequest,
    ChatResult,
    MockProvider,
    UpstreamRejectedError,
    UpstreamUnavailableError,
    Usage,
)
from prompt_puzzle.providers.demo_mode import QuotaGuardedProvider, UnlimitedQuota

pytestmark = pytest.mark.db

PROMPT = "secret prompt"
BODY: dict[str, Any] = {"model": "mock", "messages": [{"role": "user", "content": PROMPT}]}

type MakeClient = Callable[[bool], TestClient]


class _Broken(MockProvider):
    name = "broken"

    def __init__(self, error: Exception) -> None:
        super().__init__()
        self.error = error

    async def complete(self, request: ChatRequest) -> ChatResult:
        raise self.error

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatChunk]:
        raise self.error
        yield  # pragma: no cover - makes this an async generator


class _Interrupted(MockProvider):
    """Sends one chunk, then loses the upstream connection."""

    name = "interrupted"

    async def stream(self, request: ChatRequest) -> AsyncGenerator[ChatChunk]:
        yield ChatChunk(provider=self.name, model="real-model", content="partial")
        raise UpstreamUnavailableError("stream_APIConnectionError")


def _router() -> ModelRouter:
    mock = MockProvider(usage=Usage(prompt_tokens=40, completion_tokens=10))
    flaky = QuotaGuardedProvider(
        _Broken(UpstreamUnavailableError("rate_limited")), mock, UnlimitedQuota()
    )
    return ModelRouter(
        {
            "mock": Route(mock, "mock"),
            "flaky": Route(flaky, "real-model"),
            "picky": Route(_Broken(UpstreamRejectedError(400)), "real-model"),
            "interrupted": Route(_Interrupted(), "real-model"),
        }
    )


@pytest.fixture
def make_client(migrated_database_url: str, clock: FakeClock) -> Iterator[MakeClient]:
    clients: list[TestClient] = []

    def make(store_content: bool = False) -> TestClient:
        settings = Settings(database_url=migrated_database_url, audit_store_content=store_content)
        client = TestClient(create_app(settings, clock=clock, model_router=_router()))
        clients.append(client.__enter__())
        return client

    yield make
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def client(make_client: MakeClient) -> TestClient:
    return make_client(False)


@pytest.fixture
def key(migrated_database_url: str, clock: FakeClock) -> str:
    return make_tenant_key(migrated_database_url, clock)


def _auth(api_key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {api_key}"}


def _audit_rows(database_url: str) -> list[Any]:
    async def read() -> list[Any]:
        engine = create_engine(Settings(database_url=database_url))
        try:
            async with engine.connect() as connection:
                rows = await connection.execute(select(AuditLog).order_by(AuditLog.created_at))
                return list(rows)
        finally:
            await engine.dispose()

    return asyncio.run(read())


def test_completion_in_openai_format(client: TestClient, key: str) -> None:
    response = client.post("/v1/chat/completions", json=BODY, headers=_auth(key))

    assert response.status_code == 200
    assert response.headers["X-PP-Provider"] == "mock"
    body = response.json()
    assert body["object"] == "chat.completion"
    assert body["id"].startswith("chatcmpl-")
    assert body["model"] == "mock"
    message = body["choices"][0]["message"]
    assert message == {"role": "assistant", "content": "This is a mock response."}
    assert body["choices"][0]["finish_reason"] == "stop"
    assert body["usage"] == {"prompt_tokens": 40, "completion_tokens": 10, "total_tokens": 50}


def test_audit_log_records_usage_but_not_content(
    client: TestClient, key: str, migrated_database_url: str
) -> None:
    client.post("/v1/chat/completions", json=BODY, headers=_auth(key))

    [row] = _audit_rows(migrated_database_url)
    assert (row.model, row.provider, row.status, row.total_tokens) == ("mock", "mock", "ok", 50)
    assert row.request_id is not None
    assert row.prompt_content is None
    assert row.completion_content is None


def test_content_is_stored_only_when_enabled(
    make_client: MakeClient, key: str, migrated_database_url: str
) -> None:
    make_client(True).post("/v1/chat/completions", json=BODY, headers=_auth(key))

    [row] = _audit_rows(migrated_database_url)
    assert PROMPT in row.prompt_content
    assert row.completion_content == "This is a mock response."


@pytest.mark.parametrize(
    ("headers", "code"),
    [
        ({}, "missing_api_key"),
        ({"Authorization": "Basic abc"}, "missing_api_key"),
        ({"Authorization": "Bearer pp_unknown"}, "invalid_api_key"),
        ({"Authorization": "Bearer sk-not-ours"}, "invalid_api_key"),
    ],
)
def test_requests_without_a_valid_key_are_rejected(
    client: TestClient, headers: dict[str, str], code: str
) -> None:
    response = client.post("/v1/chat/completions", json=BODY, headers=headers)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == code
    assert response.json()["error"]["type"] == "authentication_error"


def test_revoked_expired_and_disabled_keys_stop_working(
    client: TestClient, migrated_database_url: str, clock: FakeClock
) -> None:
    revoked = make_tenant_key(migrated_database_url, clock)
    expiring = make_tenant_key(migrated_database_url, clock, expires_in=timedelta(minutes=5))
    other_tenant = make_tenant_key(migrated_database_url, clock, tenant="other")

    async def change() -> None:
        engine = create_engine(Settings(database_url=migrated_database_url))
        try:
            await admin.revoke_api_key(engine, revoked[:12], now=clock())
            await admin.set_tenant_active(engine, "other", active=False)
        finally:
            await engine.dispose()

    before = client.post("/v1/chat/completions", json=BODY, headers=_auth(expiring))
    assert before.status_code == 200
    asyncio.run(change())
    clock.advance(minutes=6)

    for api_key in (revoked, expiring, other_tenant):
        response = client.post("/v1/chat/completions", json=BODY, headers=_auth(api_key))
        assert response.status_code == 401


def test_key_rate_limit_returns_429_with_retry_after(
    client: TestClient, migrated_database_url: str, clock: FakeClock
) -> None:
    api_key = make_tenant_key(migrated_database_url, clock, key_rpm=2)

    statuses = [
        client.post("/v1/chat/completions", json=BODY, headers=_auth(api_key)).status_code
        for _ in range(3)
    ]
    limited = client.post("/v1/chat/completions", json=BODY, headers=_auth(api_key))
    clock.advance(minutes=1)
    recovered = client.post("/v1/chat/completions", json=BODY, headers=_auth(api_key))

    assert statuses == [200, 200, 429]
    assert limited.json()["error"]["code"] == "rate_limit_exceeded"
    assert int(limited.headers["Retry-After"]) == 31
    assert recovered.status_code == 200


def test_tenant_rate_limit_covers_all_its_keys(
    client: TestClient, migrated_database_url: str, clock: FakeClock
) -> None:
    first = make_tenant_key(migrated_database_url, clock, tenant="small", tenant_rpm=1)
    second = make_tenant_key(migrated_database_url, clock, tenant="small")

    responses = [
        client.post("/v1/chat/completions", json=BODY, headers=_auth(api_key))
        for api_key in (first, second)
    ]

    assert [r.status_code for r in responses] == [200, 429]


def test_daily_token_quota_resets_at_midnight_pacific(
    client: TestClient, migrated_database_url: str, clock: FakeClock
) -> None:
    api_key = make_tenant_key(migrated_database_url, clock, tenant="frugal", tokens_per_day=60)

    first = client.post("/v1/chat/completions", json=BODY, headers=_auth(api_key))
    second = client.post("/v1/chat/completions", json=BODY, headers=_auth(api_key))
    exhausted = client.post("/v1/chat/completions", json=BODY, headers=_auth(api_key))
    clock.advance(hours=5)  # 03:00 UTC -> 08:00 UTC, which is midnight in California
    next_day = client.post("/v1/chat/completions", json=BODY, headers=_auth(api_key))

    # 50 tokens each: the second request starts under the quota and may finish over it.
    assert [first.status_code, second.status_code, exhausted.status_code] == [200, 200, 429]
    assert exhausted.json()["error"]["code"] == "daily_quota_exceeded"
    assert next_day.status_code == 200


def test_unknown_models_are_404(client: TestClient, key: str) -> None:
    response = client.post(
        "/v1/chat/completions", json=BODY | {"model": "gpt-9"}, headers=_auth(key)
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "model_not_found"


def test_models_lists_the_routes(client: TestClient, key: str) -> None:
    response = client.get("/v1/models", headers=_auth(key))

    assert [model["id"] for model in response.json()["data"]] == [
        "flaky",
        "interrupted",
        "mock",
        "picky",
    ]


def test_upstream_failure_falls_back_to_demo_mode(
    client: TestClient, key: str, migrated_database_url: str
) -> None:
    response = client.post(
        "/v1/chat/completions", json=BODY | {"model": "flaky"}, headers=_auth(key)
    )

    assert response.status_code == 200
    assert response.headers["X-PP-Provider"] == "mock"
    assert response.json()["model"] == "mock"
    assert _audit_rows(migrated_database_url)[0].provider == "mock"


def test_upstream_rejection_is_502(
    client: TestClient, key: str, migrated_database_url: str
) -> None:
    response = client.post(
        "/v1/chat/completions", json=BODY | {"model": "picky"}, headers=_auth(key)
    )

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "upstream_rejected"
    assert _audit_rows(migrated_database_url)[0].status == "upstream_error"


@pytest.mark.parametrize(
    "change",
    [
        {"messages": []},
        {"messages": [{"role": "user", "content": "x" * 20_001}]},
        {"max_tokens": 0},
        {"temperature": 3},
        {"tools": []},
        {"messages": [{"role": "tool", "content": PROMPT}]},
    ],
)
def test_invalid_requests_are_400_without_echoing_input(
    client: TestClient, key: str, change: dict[str, Any]
) -> None:
    response = client.post("/v1/chat/completions", json=BODY | change, headers=_auth(key))

    assert response.status_code == 400
    assert response.json()["error"]["type"] == "invalid_request_error"
    assert PROMPT not in response.text
    assert "xxxx" not in response.text


def test_max_completion_tokens_is_accepted(client: TestClient, key: str) -> None:
    body = BODY | {"max_completion_tokens": 64}

    assert client.post("/v1/chat/completions", json=body, headers=_auth(key)).status_code == 200


def test_oversized_and_unsized_bodies_are_rejected(client: TestClient, key: str) -> None:
    big = client.post(
        "/v1/chat/completions",
        content=b"{" + b" " * 300_000 + b"}",
        headers=_auth(key) | {"Content-Type": "application/json"},
    )
    chunked = client.post(
        "/v1/chat/completions",
        content=iter([b"{}"]),
        headers=_auth(key) | {"Content-Type": "application/json"},
    )

    assert big.status_code == 413
    assert chunked.status_code == 411


def _events(response_text: str) -> list[str]:
    return [line.removeprefix("data: ") for line in response_text.split("\n\n") if line]


def test_streaming_sends_chunks_usage_and_done(
    client: TestClient, key: str, migrated_database_url: str
) -> None:
    body = BODY | {"stream": True, "stream_options": {"include_usage": True}}

    with client.stream("POST", "/v1/chat/completions", json=body, headers=_auth(key)) as response:
        text = response.read().decode()

    assert response.headers["content-type"].startswith("text/event-stream")
    events = _events(text)
    assert events[-1] == "[DONE]"
    chunks = [json.loads(event) for event in events[:-1]]
    assert chunks[0]["choices"][0]["delta"]["role"] == "assistant"
    deltas = [c["choices"][0]["delta"] for c in chunks if c["choices"]]
    content = "".join(delta.get("content", "") for delta in deltas)
    assert content == "This is a mock response."
    assert chunks[-1]["choices"] == []
    assert chunks[-1]["usage"]["total_tokens"] == 50
    [row] = _audit_rows(migrated_database_url)
    assert (row.streamed, row.status, row.total_tokens) == (True, "ok", 50)


def test_streaming_without_usage_option_omits_the_usage_chunk(client: TestClient, key: str) -> None:
    body = BODY | {"stream": True}

    with client.stream("POST", "/v1/chat/completions", json=body, headers=_auth(key)) as response:
        events = _events(response.read().decode())

    assert all('"usage"' not in event for event in events)


def test_streaming_falls_back_to_demo_mode(client: TestClient, key: str) -> None:
    body = BODY | {"model": "flaky", "stream": True}

    with client.stream("POST", "/v1/chat/completions", json=body, headers=_auth(key)) as response:
        assert response.headers["X-PP-Provider"] == "mock"
        assert response.read().decode().endswith("data: [DONE]\n\n")


def test_streaming_errors_before_the_first_chunk_are_http_errors(
    client: TestClient, key: str
) -> None:
    body = BODY | {"model": "picky", "stream": True}

    response = client.post("/v1/chat/completions", json=body, headers=_auth(key))

    assert response.status_code == 502


def test_streams_cut_off_mid_way_end_with_an_error_event(
    client: TestClient, key: str, migrated_database_url: str
) -> None:
    body = BODY | {"model": "interrupted", "stream": True}

    with client.stream("POST", "/v1/chat/completions", json=body, headers=_auth(key)) as response:
        events = _events(response.read().decode())

    assert json.loads(events[0])["choices"][0]["delta"]["content"] == "partial"
    assert json.loads(events[-1])["error"]["code"] == "upstream_interrupted"
    [row] = _audit_rows(migrated_database_url)
    # Usage never arrived, so it is estimated from above for the quota.
    assert (row.status, row.usage_estimated) == ("upstream_interrupted", True)
