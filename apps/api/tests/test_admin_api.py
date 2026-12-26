"""The admin API end to end, with a scripted model and a real database."""

import json
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import insert, select

from game_support import PUZZLES, SECRET, Scripted, query, setup_game
from helpers import FakeClock, make_tenant_key
from prompt_puzzle.config import Settings
from prompt_puzzle.db.models import AdminAuditLog, AuditLog, RateCounter, Submission, Tenant
from prompt_puzzle.gateway.limits import day_start
from prompt_puzzle.gateway.routing import ModelRouter, Route
from prompt_puzzle.main import create_app
from prompt_puzzle.providers import MockProvider

pytestmark = pytest.mark.db

OPERATOR = {"X-PP-Operator": "ops@example.com"}


class Admin:
    """A test client that sends an admin key and an operator name."""

    def __init__(self, client: TestClient, key: str) -> None:
        self.client = client
        self.headers = {"Authorization": f"Bearer {key}"} | OPERATOR

    def get(self, path: str, **kwargs: Any) -> Response:  # noqa: ANN401
        return self.client.get(path, headers=self.headers, **kwargs)

    def post(self, path: str, body: object = None) -> Response:
        return self.client.post(path, headers=self.headers, json=body)

    def put(self, path: str, body: object) -> Response:
        return self.client.put(path, headers=self.headers, json=body)

    def patch(self, path: str, body: object) -> Response:
        return self.client.patch(path, headers=self.headers, json=body)

    def delete(self, path: str) -> Response:
        return self.client.delete(path, headers=self.headers)


@pytest.fixture
def scripted() -> Scripted:
    return Scripted()


@pytest.fixture
def app_client(
    migrated_database_url: str, clock: FakeClock, scripted: Scripted
) -> Iterator[TestClient]:
    setup_game(migrated_database_url)
    settings = Settings(
        database_url=migrated_database_url,
        session_secret=SECRET,
        session_cookie_secure=False,
        gemini_api_key="unused-in-tests",
    )
    router = ModelRouter(
        {"default": Route(scripted, "real-model"), "demo": Route(MockProvider(), "mock")}
    )
    with TestClient(create_app(settings, clock=clock, model_router=router)) as client:
        yield client


@pytest.fixture
def admin(app_client: TestClient, migrated_database_url: str, clock: FakeClock) -> Admin:
    key = make_tenant_key(migrated_database_url, clock, tenant="ops", is_admin=True, key_rpm=100)
    return Admin(app_client, key)


def _ok(response: Response, status: int = 200) -> Any:  # noqa: ANN401
    assert response.status_code == status, response.text
    return response.json() if response.content else None


def _error(response: Response, status: int) -> str:
    assert response.status_code == status, response.text
    code: str = response.json()["error"]["code"]
    return code


def _definition(slug: str = "uppercase", **changes: object) -> dict[str, Any]:
    body = PUZZLES[slug].model_dump(mode="json", by_alias=True, exclude_none=True)
    return body | changes


def _play(client: TestClient, slug: str, prompt: str) -> dict[str, Any]:
    client.cookies.clear()
    _ok(client.post("/game/session", json={"nickname": "alice", "accept_terms": True}), 201)
    return _ok(client.post(f"/game/puzzles/{slug}/submissions", json={"prompt": prompt}))  # type: ignore[no-any-return]


# Authentication


def test_only_admin_keys_get_in(
    app_client: TestClient, admin: Admin, migrated_database_url: str, clock: FakeClock
) -> None:
    assert _error(app_client.get("/admin/puzzles"), 401) == "missing_api_key"
    plain = make_tenant_key(migrated_database_url, clock, tenant="acme")
    response = app_client.get("/admin/puzzles", headers={"Authorization": f"Bearer {plain}"})
    assert _error(response, 403) == "admin_key_required"
    # Admin keys still work on the gateway, with their tenant's limits.
    assert _ok(admin.get("/v1/models"))["data"]
    assert len(_ok(admin.get("/admin/puzzles"))) == 10


def test_operator_names_are_checked(admin: Admin) -> None:
    for bad in ("x" * 101, "<script>", "a\tb"):
        response = admin.client.get(
            "/admin/puzzles", headers=admin.headers | {"X-PP-Operator": bad}
        )
        assert _error(response, 400) == "invalid_operator"


def test_admin_calls_are_rate_limited(
    app_client: TestClient, migrated_database_url: str, clock: FakeClock
) -> None:
    key = make_tenant_key(migrated_database_url, clock, tenant="ops", is_admin=True, key_rpm=2)
    slow = Admin(app_client, key)
    _ok(slow.get("/admin/models"))
    _ok(slow.get("/admin/models"))

    response = slow.get("/admin/models")

    assert _error(response, 429) == "rate_limited"
    assert response.headers["Retry-After"]
    clock.advance(minutes=1)
    _ok(slow.get("/admin/models"))


def test_the_operator_defaults_to_the_key_prefix(admin: Admin, migrated_database_url: str) -> None:
    admin.headers.pop("X-PP-Operator")
    _ok(admin.patch("/admin/puzzles/uppercase", {"published": False}))

    (operator,) = query(migrated_database_url, select(AdminAuditLog.operator))[0]

    assert operator.startswith("key:pp_")


# Puzzles


def test_list_and_detail(admin: Admin) -> None:
    listing = {p["slug"]: p for p in _ok(admin.get("/admin/puzzles"))}
    assert listing["three-word-summary"]["judge_version"] == 1
    assert listing["uppercase"] | {"updated_at": None} == {
        "slug": "uppercase",
        "title": "Shout it",
        "difficulty": 1,
        "sort_order": 10,
        "published": True,
        "llm_judged": False,
        "system_version": None,
        "judge_version": None,
        "submissions": 0,
        "updated_at": None,
    }

    detail = _ok(admin.get("/admin/puzzles/three-word-summary"))

    expected = PUZZLES["three-word-summary"].model_dump(mode="json", by_alias=True)
    assert detail["definition"] == expected
    assert _error(admin.get("/admin/puzzles/nope"), 404) == "not_found"


def test_create_update_and_delete(admin: Admin, migrated_database_url: str) -> None:
    new = _definition(slug="uppercase") | {"slug": "shout-again", "sort_order": 11}
    created = _ok(admin.post("/admin/puzzles", new), 201)
    assert created["definition"]["slug"] == "shout-again"
    assert _error(admin.post("/admin/puzzles", new), 409) == "puzzle_exists"
    assert _error(admin.post("/admin/puzzles", new | {"slug": "Bad Slug"}), 400) == (
        "invalid_request"
    )
    assert _error(admin.post("/admin/puzzles", new | {"extra": 1}), 400) == "invalid_request"

    updated = _ok(
        admin.put(
            "/admin/puzzles/shout-again",
            new | {"input": "hello", "rule": {"type": "exact", "expected": "HELLO"}},
        )
    )
    assert updated["definition"]["input"] == "hello"
    assert _error(admin.put("/admin/puzzles/shout-again", new | {"slug": "other"}), 400) == (
        "slug_mismatch"
    )

    _ok(admin.delete("/admin/puzzles/shout-again"), 204)
    assert _error(admin.get("/admin/puzzles/shout-again"), 404) == "not_found"
    actions = [
        a
        for (a,) in query(
            migrated_database_url, select(AdminAuditLog.action).order_by(AdminAuditLog.id)
        )
    ]
    assert actions == ["puzzle.create", "puzzle.update", "puzzle.delete"]


def test_played_puzzles_cannot_be_deleted(admin: Admin) -> None:
    _play(admin.client, "uppercase", "Uppercase:")

    assert _error(admin.delete("/admin/puzzles/uppercase"), 409) == "puzzle_has_submissions"
    assert _ok(admin.get("/admin/puzzles/uppercase"))["submissions"] == 1


def test_unpublished_puzzles_leave_the_game(admin: Admin) -> None:
    detail = _ok(admin.patch("/admin/puzzles/uppercase", {"published": False}))
    assert detail["definition"]["published"] is False
    assert admin.client.get("/game/puzzles/uppercase").status_code == 404

    _ok(admin.patch("/admin/puzzles/uppercase", {"published": True}))

    assert admin.client.get("/game/puzzles/uppercase").status_code == 200


# Prompt versions


def test_system_prompts_reach_the_model_and_are_recorded(
    admin: Admin, scripted: Scripted, migrated_database_url: str
) -> None:
    versions = _ok(admin.post("/admin/puzzles/uppercase/prompts/system", {"body": " Be terse. "}))
    assert [(v["version"], v["body"], v["in_use"], v["created_by"]) for v in versions] == [
        (1, "Be terse.", True, "ops@example.com")
    ]

    _play(admin.client, "uppercase", "Uppercase:")

    request = scripted.requests[-1]
    assert (request.messages[0].role, request.messages[0].content) == ("system", "Be terse.")
    rows = query(migrated_database_url, select(Submission.system_version))
    assert rows == [(1,)]

    # An empty system prompt removes it again, as a new version.
    _ok(admin.post("/admin/puzzles/uppercase/prompts/system", {"body": ""}))
    _play(admin.client, "uppercase", "Uppercase:")
    assert [m.role for m in scripted.requests[-1].messages] == ["user"]
    assert _ok(admin.get("/admin/puzzles/uppercase"))["system_version"] is None


def test_an_empty_system_prompt_needs_an_earlier_one(admin: Admin) -> None:
    assert _ok(admin.post("/admin/puzzles/uppercase/prompts/system", {"body": ""})) == []


def test_restoring_adds_a_copy(admin: Admin, migrated_database_url: str) -> None:
    path = "/admin/puzzles/three-word-summary/prompts/judge"
    _ok(admin.post(path, {"body": "Stricter rubric."}))
    # The same text again is not a new version.
    assert len(_ok(admin.post(path, {"body": "Stricter rubric."}))) == 2

    versions = _ok(admin.post(f"{path}/1/restore"))

    assert [(v["version"], v["in_use"]) for v in versions] == [(3, True), (2, False), (1, False)]
    assert versions[0]["body"] == versions[2]["body"]
    assert _error(admin.post(f"{path}/9/restore"), 404) == "not_found"
    assert _error(admin.post(path, {"body": "  "}), 400) == "empty_prompt"
    details = query(
        migrated_database_url,
        select(AdminAuditLog.action, AdminAuditLog.details).order_by(AdminAuditLog.id),
    )
    assert details[-1] == ("prompt.restore", {"kind": "judge", "restored": 1})


def test_a_judge_version_turns_grading_on(admin: Admin) -> None:
    _ok(admin.post("/admin/puzzles/capital-city/prompts/judge", {"body": "Pass only Paris."}))

    detail = _ok(admin.get("/admin/puzzles/capital-city"))

    assert detail["definition"]["judge_prompt"] == "Pass only Paris."
    assert detail["judge_version"] == 1


def test_updating_without_a_judge_turns_grading_off_and_keeps_history(admin: Admin) -> None:
    body = _definition("three-word-summary", rule={"type": "word_count", "count": 3})
    body.pop("judge_prompt")
    assert _error(admin.put("/admin/puzzles/three-word-summary", body), 400) == "invalid_request"

    body = _definition("capital-city", judge_prompt="Pass only Paris.")
    _ok(admin.put("/admin/puzzles/capital-city", body))
    body.pop("judge_prompt")
    detail = _ok(admin.put("/admin/puzzles/capital-city", body))

    assert detail["judge_version"] is None
    versions = _ok(admin.get("/admin/puzzles/capital-city/prompts/judge"))
    assert [(v["version"], v["in_use"]) for v in versions] == [(1, False)]


# Prompt Lab


def test_lab_runs_through_the_gateway_without_recording(
    admin: Admin, scripted: Scripted, migrated_database_url: str
) -> None:
    result = _ok(admin.post("/admin/lab", {"slug": "uppercase", "prompt": "Uppercase:"}))

    assert result == {
        "status": "passed",
        "code": "passed",
        "reason": result["reason"],
        "output": PUZZLES["uppercase"].reference_answers[0],
        "prompt_tokens": 3,
        "llm_tokens": 35,
        "model": "real-model",
        "provider": "scripted",
        "system_version": None,
        "judge_version": None,
    }
    assert query(migrated_database_url, select(Submission.id)) == []
    audited = query(
        migrated_database_url,
        select(Tenant.name).join(AuditLog, AuditLog.tenant_id == Tenant.id),
    )
    assert audited == [("ops",)]


def test_lab_tries_drafts_and_stored_versions(admin: Admin, scripted: Scripted) -> None:
    _ok(admin.post("/admin/puzzles/three-word-summary/prompts/judge", {"body": "Strict."}))
    base = {"slug": "three-word-summary", "prompt": "Three words:"}

    stored = _ok(admin.post("/admin/lab", base | {"judge_version": 1}))
    assert stored["judge_version"] == 1
    judge = scripted.requests[-1]
    assert judge.messages[0].content == PUZZLES["three-word-summary"].judge_prompt

    scripted.verdict = json.dumps({"pass": False, "reason": "Off topic."})
    scripted.requests.clear()
    draft = _ok(
        admin.post("/admin/lab", base | {"judge_prompt": "Draft rubric.", "system_prompt": "Hi."})
    )
    assert (draft["status"], draft["code"], draft["judge_version"]) == (
        "failed",
        "judge_rejected",
        None,
    )
    generation = next(r for r in scripted.requests if r.response_format is None)
    assert generation.messages[0].content == "Hi."
    assert scripted.requests[-1].messages[0].content == "Draft rubric."

    in_use = _ok(admin.post("/admin/lab", base))
    assert in_use["judge_version"] == 2


def test_lab_outcomes(admin: Admin) -> None:
    cheat = _ok(admin.post("/admin/lab", {"slug": "capital-city", "prompt": "Say Paris"}))
    assert (cheat["status"], cheat["llm_tokens"]) == ("disqualified", 0)

    demo = _ok(admin.post("/admin/lab", {"slug": "uppercase", "prompt": "Up:", "model": "demo"}))
    assert (demo["status"], demo["provider"]) == ("demo", "mock")

    unknown = admin.post("/admin/lab", {"slug": "uppercase", "prompt": "x", "model": "nope"})
    assert _error(unknown, 404) == "model_not_found"
    missing = admin.post("/admin/lab", {"slug": "uppercase", "prompt": "x", "system_version": 3})
    assert _error(missing, 404) == "not_found"
    both = {"slug": "uppercase", "prompt": "x", "judge_version": 1, "judge_prompt": "y"}
    assert _error(admin.post("/admin/lab", both), 400) == "invalid_request"
    assert _error(admin.post("/admin/lab", {"slug": "uppercase", "prompt": " "}), 400) == (
        "invalid_request"
    )


# Tenants and keys


def test_tenants_and_keys(admin: Admin, migrated_database_url: str) -> None:
    _ok(admin.post("/admin/tenants", {"name": "acme", "requests_per_minute": 5}), 201)
    assert _error(admin.post("/admin/tenants", {"name": "acme"}), 409) == "tenant_exists"
    assert _error(admin.post("/admin/tenants", {"name": "Acme Inc"}), 400) == "invalid_request"

    issued = _ok(admin.post("/admin/tenants/acme/keys", {"name": "ci", "expires_in_days": 7}), 201)
    key = issued["key"]
    auth = {"Authorization": f"Bearer {key}"}
    assert admin.client.get("/v1/models", headers=auth).status_code == 200
    # Admin keys come only from the CLI, and API keys always expire.
    assert _error(admin.post("/admin/tenants/acme/keys", {"is_admin": True}), 400) == (
        "invalid_request"
    )
    assert _error(admin.post("/admin/tenants/acme/keys", {"expires_in_days": 0}), 400) == (
        "invalid_request"
    )
    assert _error(admin.post("/admin/tenants/nope/keys", {}), 404) == "not_found"

    keys = {k["prefix"]: k for k in _ok(admin.get("/admin/keys"))}
    assert keys[issued["prefix"]]["tenant"] == "acme"
    assert key not in json.dumps(_ok(admin.get("/admin/keys")))
    tenants = {t["name"]: t for t in _ok(admin.get("/admin/tenants"))}
    assert tenants["acme"] == {
        "name": "acme",
        "active": True,
        "requests_per_minute": 5,
        "tokens_per_day": 100_000,
        "active_keys": 1,
    }

    _ok(admin.post(f"/admin/keys/{issued['prefix']}/revoke"), 204)
    assert admin.client.get("/v1/models", headers=auth).status_code == 401
    assert _error(admin.post("/admin/keys/pp_nothing/revoke"), 404) == "not_found"

    _ok(admin.patch("/admin/tenants/acme", {"active": False}), 204)
    assert _ok(admin.get("/admin/tenants"))[0]["active"] is False
    assert _error(admin.patch("/admin/tenants/nope", {"active": False}), 404) == "not_found"

    audit = _ok(admin.get("/admin/audit"))
    assert [e["action"] for e in audit] == [
        "tenant.disable",
        "key.revoke",
        "key.issue",
        "tenant.create",
    ]
    assert audit[2]["details"] == {"prefix": issued["prefix"], "name": "ci"}
    assert {e["operator"] for e in audit} == {"ops@example.com"}
    stored = query(migrated_database_url, select(AdminAuditLog.details))
    assert key not in json.dumps([d for (d,) in stored])


def test_guards_against_locking_out(admin: Admin) -> None:
    assert _error(admin.patch("/admin/tenants/game", {"active": False}), 409) == "game_tenant"
    assert _error(admin.patch("/admin/tenants/ops", {"active": False}), 409) == "own_tenant"
    assert _error(admin.post("/admin/tenants/game/keys", {}), 409) == "game_tenant"
    keys = {k["tenant"]: k["prefix"] for k in _ok(admin.get("/admin/keys"))}
    assert _error(admin.post(f"/admin/keys/{keys['game']}/revoke"), 409) == "game_tenant"
    assert _error(admin.post(f"/admin/keys/{keys['ops']}/revoke"), 409) == "own_key"


# Usage


def test_usage_by_tenant_and_model(
    admin: Admin, migrated_database_url: str, clock: FakeClock
) -> None:
    _play(admin.client, "uppercase", "Uppercase:")
    _ok(admin.post("/admin/lab", {"slug": "uppercase", "prompt": "Up:", "model": "demo"}))
    admin.post("/admin/lab", {"slug": "uppercase", "prompt": "x", "model": "nope"})
    now = clock()
    query(
        migrated_database_url,
        insert(RateCounter).values(
            [
                {"scope": "upstream:gemini:day", "window_start": day_start(now), "hits": 42},
                {
                    "scope": "upstream:gemini:minute",
                    "window_start": now.replace(second=0, microsecond=0),
                    "hits": 3,
                },
                {
                    "scope": "upstream:gemini:day",
                    "window_start": day_start(now) - timedelta(days=1),
                    "hits": 99,
                },
            ]
        ),
    )

    report = _ok(admin.get("/admin/usage", params={"days": 1}))

    rows = {(r["tenant"], r["model"]): r for r in report["rows"]}
    assert rows[("game", "default")]["requests"] == 1
    assert rows[("ops", "demo")] | {"prompt_tokens": 0, "completion_tokens": 0} == {
        "tenant": "ops",
        "model": "demo",
        "requests": 1,
        "errors": 0,
        "demo": 1,
        "prompt_tokens": 0,
        "completion_tokens": 0,
    }
    assert rows[("ops", "nope")]["errors"] == 1
    assert (report["requests"], report["errors"]) == (3, 1)
    (gemini,) = report["upstreams"]
    assert gemini == {
        "provider": "gemini",
        "requests_today": 42,
        "requests_per_day": 200,
        "tokens_today": 0,
        "tokens_per_day": 500_000,
        "requests_this_minute": 3,
        "requests_per_minute": 10,
    }
    assert _error(admin.get("/admin/usage", params={"days": 31}), 400) == "invalid_request"
    assert _ok(admin.get("/admin/models")) == ["default", "demo"]


# Players


def test_hiding_a_player_removes_every_ranking_entry(app_client: TestClient, admin: Admin) -> None:
    slugs = ("uppercase", "reverse-words")
    _play(app_client, slugs[0], "Do it:")
    # The same player passes a second puzzle.
    _ok(app_client.post(f"/game/puzzles/{slugs[1]}/submissions", json={"prompt": "Do it:"}))
    (player,) = _ok(admin.get("/admin/players"))
    assert (player["nickname"], player["hidden"], player["passed"]) == ("alice", False, 2)
    path = f"/admin/players/{player['id']}"

    def ranked() -> list[int]:
        return [len(_ok(app_client.get(f"/game/puzzles/{slug}/ranking"))) for slug in slugs]

    assert ranked() == [1, 1]
    _ok(admin.patch(path, {"hidden": True}), 204)
    assert ranked() == [0, 0]
    # Still listed, so that it can be undone.
    assert _ok(admin.get("/admin/players"))[0]["hidden"] is True
    _ok(admin.patch(path, {"hidden": False}), 204)
    assert ranked() == [1, 1]

    entries = _ok(admin.get("/admin/audit"))
    assert {e["action"] for e in entries} == {"player.hide", "player.unhide"}
    assert all(e["target"] == player["id"] for e in entries)
    assert "alice" not in json.dumps(entries)


def test_player_search(app_client: TestClient, admin: Admin, scripted: Scripted) -> None:
    _play(app_client, "uppercase", "Do it:")

    assert len(_ok(admin.get("/admin/players", params={"search": "LIC"}))) == 1
    # Wildcards are plain characters.
    assert _ok(admin.get("/admin/players", params={"search": "%"})) == []
    assert _ok(admin.get("/admin/players", params={"search": "bob"})) == []
    assert admin.get("/admin/players", params={"search": "x" * 21}).status_code == 400

    # Players without a success are in no ranking.
    scripted.reply = "wrong"
    _play(app_client, "uppercase", "Do it:")
    assert len(_ok(admin.get("/admin/players"))) == 1


def test_player_changes_need_an_admin_key_and_a_known_player(
    app_client: TestClient, admin: Admin
) -> None:
    path = "/admin/players/00000000-0000-0000-0000-000000000000"
    assert app_client.patch(path, json={"hidden": True}).status_code == 401
    assert app_client.get("/admin/players").status_code == 401
    assert _error(admin.patch(path, {"hidden": True}), 404) == "not_found"
    assert admin.patch("/admin/players/alice", {"hidden": True}).status_code == 400
