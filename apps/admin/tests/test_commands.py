import json
from typing import Any

import httpx
import pytest

from fake_api import DEFINITION, FakeApi, detail, error, version
from prompt_puzzle_admin.commands import BY_NAME, COMMANDS, Console, Expect, parse


@pytest.fixture
def api() -> FakeApi:
    return FakeApi()


@pytest.fixture
async def console(api: FakeApi) -> Console:
    return Console(api.client())


def test_parse() -> None:
    assert parse("/Show  uppercase ") == ("show", ["uppercase"])
    assert parse("/") == ("", [])
    assert parse("hello") is None


def test_parse_with_a_command_picked_from_the_menu() -> None:
    assert parse("", selected="puzzles") == ("puzzles", [])
    assert parse("uppercase", selected="show") == ("show", ["uppercase"])
    # Typing the command again after picking it must not make it an argument.
    assert parse("/puzzles", selected="puzzles") == ("puzzles", [])
    assert parse(" /show uppercase", selected="show") == ("show", ["uppercase"])


def test_every_command_has_a_handler_and_destructive_ones_are_marked() -> None:
    for command in COMMANDS:
        assert hasattr(Console, "_" + command.name.replace("-", "_")), command.name
    assert {c.name for c in COMMANDS if c.destructive} == {"delete", "tenant-disable", "revoke"}


async def test_unknown_commands_and_wrong_arguments(console: Console) -> None:
    assert "Unknown command" in (await console.run("nope", [])).text
    assert (await console.run("show", [])).text == "Usage: `/show <slug>`"
    assert "Usage" in (await console.run("prompts", ["uppercase", "other"])).text
    assert "positive whole number" in (await console.run("usage", ["-1"])).text
    assert "| `/help` |" in (await console.run("help", [])).text


async def test_requests_carry_the_key_and_operator(api: FakeApi, console: Console) -> None:
    api.on("GET", "/admin/models", ["default"])

    assert (await console.run("models", [])).text == "`default`"

    request = api.requests[0]
    assert request.headers["Authorization"] == "Bearer pp_admin"
    assert request.headers["X-PP-Operator"] == "ops@example.com"


async def test_api_errors_are_shown_escaped(api: FakeApi, console: Console) -> None:
    api.on("GET", "/admin/puzzles/uppercase", error(404, "not_found", "puzzle <x> not found"))

    reply = await console.run("show", ["uppercase"])

    assert reply.text == r"**Not done** (not\_found): puzzle \<x\> not found"


async def test_unreachable_api_and_odd_errors(console: Console) -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    unreachable = Console(
        type(console.client)(
            "http://api.test", "pp_admin", "ops", transport=httpx.MockTransport(broken)
        )
    )
    assert "unreachable" in (await unreachable.run("models", [])).text
    odd = Console(
        type(console.client)(
            "http://api.test",
            "pp_admin",
            "ops",
            transport=httpx.MockTransport(lambda r: httpx.Response(502, text="bad gateway")),
        )
    )
    assert "returned 502" in (await odd.run("models", [])).text


async def test_path_segments_cannot_escape(console: Console) -> None:
    reply = await console.run("show", ["../keys"])

    assert "Not a valid name" in reply.text


async def test_puzzle_list_and_show(api: FakeApi, console: Console) -> None:
    api.on(
        "GET",
        "/admin/puzzles",
        [
            {
                "slug": "uppercase",
                "title": "Shout | it",
                "published": True,
                "llm_judged": False,
                "system_version": None,
                "judge_version": None,
                "submissions": 3,
            }
        ],
    )
    api.on("GET", "/admin/puzzles/uppercase", detail())

    listing = (await console.run("puzzles", [])).text
    shown = (await console.run("show", ["uppercase"])).text

    assert r"| uppercase | Shout \| it | yes | rule | - | - | 3 |" in listing
    assert "**Shout it** (`uppercase`) · published · 0 submissions" in shown
    assert 'slug = "uppercase"' in shown
    assert "system_prompt" not in shown  # TOML has no null


async def test_edit_round_trip(api: FakeApi, console: Console) -> None:
    api.on("GET", "/admin/puzzles/uppercase", detail())
    api.on(
        "PUT", "/admin/puzzles/uppercase", lambda r, body: httpx.Response(200, json=detail(**body))
    )

    asked = await console.run("edit", ["uppercase"])
    assert asked.expect == Expect("edit", ("uppercase",))
    toml = asked.text.split("```toml\n")[1].split("\n```")[0]

    saved = await console.resume(asked.expect, "```toml\n" + toml.replace("fox", "cat") + "\n```")

    assert saved.text.startswith("Saved `uppercase`.")
    (body,) = api.bodies("PUT", "/admin/puzzles/uppercase")
    assert body["input"] == "the quick brown cat"
    assert "system_prompt" not in body


async def test_new_accepts_a_puzzles_table_and_rejects_bad_toml(
    api: FakeApi, console: Console
) -> None:
    api.on("POST", "/admin/puzzles", lambda r, body: httpx.Response(201, json=detail(**body)))
    asked = await console.run("new", [])
    assert asked.expect == Expect("new", ())

    created = await console.resume(asked.expect, '[[puzzles]]\nslug = "uppercase"\n')
    assert created.text.startswith("Created `uppercase`.")
    assert api.bodies("POST", "/admin/puzzles") == [{"slug": "uppercase"}]

    assert "not valid TOML" in (await console.resume(asked.expect, "slug = ")).text
    two = '[[puzzles]]\nslug = "a"\n[[puzzles]]\nslug = "b"\n'
    assert "one puzzle at a time" in (await console.resume(asked.expect, two)).text
    assert "longer than" in (await console.resume(asked.expect, "x" * 20_001)).text


async def test_publishing_and_deleting(api: FakeApi, console: Console) -> None:
    api.on("PATCH", "/admin/puzzles/uppercase", detail())
    api.on("DELETE", "/admin/puzzles/uppercase", httpx.Response(204))

    assert "hidden" in (await console.run("unpublish", ["uppercase"])).text
    assert "is published" in (await console.run("publish", ["uppercase"])).text
    assert "Deleted" in (await console.run("delete", ["uppercase"])).text
    assert api.bodies("PATCH", "/admin/puzzles/uppercase") == [
        {"published": False},
        {"published": True},
    ]


async def test_prompt_versions_and_diffs(api: FakeApi, console: Console) -> None:
    versions = [version(2, "Be strict.", in_use=True), version(1, "Be fair.")]
    api.on("GET", "/admin/puzzles/uppercase/prompts/judge", versions)
    api.on("GET", "/admin/puzzles/uppercase/prompts/system", [])

    shown = (await console.run("prompts", ["uppercase", "judge"])).text
    assert "| v2 | yes | ops |" in shown
    assert "| v1 | - | puzzles.toml |" in shown
    assert "-Be fair." in shown
    assert "+Be strict." in shown
    assert "has no system prompt" in (await console.run("prompts", ["uppercase", "system"])).text
    assert "`system` or `judge`" in (await console.run("prompts", ["uppercase", "other"])).text

    compared = (await console.run("diff", ["uppercase", "judge", "v1", "2"])).text
    assert "+Be strict." in compared
    assert (
        "Versions available: 1, 2"
        in (await console.run("diff", ["uppercase", "judge", "1", "7"])).text
    )


async def test_saving_and_restoring_prompts(api: FakeApi, console: Console) -> None:
    api.on("GET", "/admin/puzzles/uppercase", detail())
    api.on(
        "POST",
        "/admin/puzzles/uppercase/prompts/system",
        [version(1, "Be terse.", in_use=True)],
    )
    api.on(
        "POST",
        "/admin/puzzles/uppercase/prompts/judge/1/restore",
        [version(3, "Be fair.", in_use=True), version(2, "Be strict."), version(1, "Be fair.")],
    )

    asked = await console.run("prompt", ["uppercase", "system"])
    assert asked.expect == Expect("prompt", ("uppercase", "system"))
    assert "removes the system prompt" in asked.text
    saved = await console.resume(asked.expect, "```\nBe terse.\n```")
    assert "| v1 | yes |" in saved.text
    assert api.bodies("POST", "/admin/puzzles/uppercase/prompts/system") == [{"body": "Be terse."}]

    restored = await console.run("restore", ["uppercase", "judge", "1"])
    assert restored.text.startswith("Restored v1 as v3.")


async def test_lab_grid_with_drafts(api: FakeApi, console: Console) -> None:
    api.on("GET", "/admin/puzzles/uppercase", detail())

    def lab(request: httpx.Request, body: Any) -> httpx.Response:  # noqa: ANN401
        if body["model"] == "broken":
            return error(503, "upstream_error", "upstream failed")
        return httpx.Response(
            200,
            json={
                "status": "passed" if body.get("system_prompt") is None else "failed",
                "code": "passed",
                "reason": "ok",
                "output": "THE | QUICK\nBROWN FOX",
                "prompt_tokens": 3,
                "llm_tokens": 30,
                "model": body["model"],
                "provider": "gemini",
                "system_version": None,
                "judge_version": None,
            },
        )

    api.on("POST", "/admin/lab", lab)
    assert (
        "No draft system prompt"
        in (await console.run("lab", ["uppercase", "system=current,draft"])).text
    )

    asked = await console.run("draft", ["uppercase", "system"])
    await console.resume(asked.expect, "Answer in capitals.")  # type: ignore[arg-type]
    asked = await console.run("lab", ["uppercase", "models=default,broken", "system=current,draft"])
    assert "run 4 time(s)" in asked.text
    assert asked.expect is not None

    result = (await console.resume(asked.expect, " Uppercase: ")).text

    bodies = api.bodies("POST", "/admin/lab")
    assert [(b["model"], b.get("system_prompt")) for b in bodies] == [
        ("default", None),
        ("default", "Answer in capitals."),
        ("broken", None),
        ("broken", "Answer in capitals."),
    ]
    assert {b["prompt"] for b in bodies} == {"Uppercase:"}
    assert (
        r"| default | none | none | ✅ passed (passed) | 3 | 30 | THE \| QUICK BROWN FOX |"
        in result
    )
    assert "| default | draft | none | ❌ failed (passed) |" in result
    assert (
        "| broken | current | current | error: upstream\\_error | - | - | upstream failed |"
        in result
    )


async def test_lab_options_are_checked(console: Console, api: FakeApi) -> None:
    api.on("GET", "/admin/puzzles/uppercase", detail())
    assert "Unknown option" in (await console.run("lab", ["uppercase", "speed=fast"])).text
    too_many = ["uppercase", "models=a,b,c,d,e", "system=1,2,3"]
    assert "the limit is 12" in (await console.run("lab", too_many)).text
    assert "positive whole number" in (await console.run("lab", ["uppercase", "judge=x"])).text
    asked = await console.run("lab", ["uppercase", "system=none", "judge=2"])
    assert asked.expect is not None
    assert "empty" in (await console.resume(asked.expect, "  ")).text


async def test_usage(api: FakeApi, console: Console) -> None:
    api.on(
        "GET",
        "/admin/usage",
        {
            "since": "2026-12-20T00:00:00-08:00",
            "days": 7,
            "requests": 200,
            "errors": 5,
            "rows": [
                {
                    "tenant": "game",
                    "model": "default",
                    "requests": 200,
                    "errors": 5,
                    "demo": 1,
                    "prompt_tokens": 12345,
                    "completion_tokens": 678,
                }
            ],
            "upstreams": [
                {
                    "provider": "gemini",
                    "requests_today": 50,
                    "requests_per_day": 200,
                    "tokens_today": 1000,
                    "tokens_per_day": 500000,
                    "requests_this_minute": 1,
                    "requests_per_minute": 10,
                }
            ],
        },
    )

    text = (await console.run("usage", ["7"])).text

    assert "200 requests, 5 errors (2.5%)" in text
    assert "| game | default | 200 | 5 | 1 | 12,345 | 678 |" in text
    assert "| gemini | 50 / 200 (25%) | 1,000 / 500,000 (0%) | 1 / 10 (10%) |" in text
    assert api.requests[0].url.params["days"] == "7"


async def test_tenants_keys_and_audit(api: FakeApi, console: Console) -> None:
    api.on(
        "GET",
        "/admin/tenants",
        [
            {
                "name": "acme",
                "active": False,
                "requests_per_minute": 60,
                "tokens_per_day": 100000,
                "active_keys": 0,
            }
        ],
    )
    api.on("POST", "/admin/tenants", httpx.Response(201))
    api.on("PATCH", "/admin/tenants/acme", httpx.Response(204))
    api.on(
        "GET",
        "/admin/keys",
        [
            {
                "prefix": "pp_abc",
                "tenant": "ops",
                "name": "console",
                "revoked_at": None,
                "expires_at": None,
                "is_admin": True,
            }
        ],
    )
    api.on(
        "POST",
        "/admin/tenants/acme/keys",
        httpx.Response(
            201,
            json={"key": "pp_new_key", "prefix": "pp_new", "expires_at": "2027-01-02T00:00:00Z"},
        ),
    )
    api.on("POST", "/admin/keys/pp_abc/revoke", httpx.Response(204))
    api.on(
        "GET",
        "/admin/audit",
        [
            {
                "created_at": "2026-12-26T01:02:03+00:00",
                "operator": "ops@example.com",
                "action": "key.issue",
                "target": "acme",
                "details": {"prefix": "pp_new"},
            }
        ],
    )

    assert "| acme | no | 60 | 100,000 | 0 |" in (await console.run("tenants", [])).text
    assert "Created" in (await console.run("tenant-new", ["acme", "5"])).text
    assert api.bodies("POST", "/admin/tenants") == [
        {"name": "acme", "requests_per_minute": 5, "tokens_per_day": 100_000}
    ]
    assert "Enabled" in (await console.run("tenant-enable", ["acme"])).text
    assert "Disabled" in (await console.run("tenant-disable", ["acme"])).text
    assert (
        "| pp\\_abc | ops | console | active (admin) | never |"
        in (await console.run("keys", [])).text
    )
    issued = (await console.run("key-new", ["acme", "ci", "7"])).text
    assert "```\npp_new_key\n```" in issued
    assert api.bodies("POST", "/admin/tenants/acme/keys") == [{"name": "ci", "expires_in_days": 7}]
    assert "Revoked" in (await console.run("revoke", ["pp_abc"])).text
    audit = (await console.run("audit", ["5"])).text
    assert "| 2026-12-26 01:02:03 | ops@example.com | key.issue | acme | prefix=pp\\_new |" in audit


def test_commands_have_unique_names() -> None:
    assert len(BY_NAME) == len(COMMANDS)
    assert DEFINITION["slug"] == "uppercase"


async def test_players_are_listed_escaped_and_can_be_hidden(api: FakeApi, console: Console) -> None:
    player = {
        "id": "0198-id",
        "nickname": "bad <b>name",
        "hidden": False,
        "passed": 2,
        "last_passed_at": "2026-12-27T01:02:03+00:00",
    }
    api.on("GET", "/admin/players", [player])
    api.on("PATCH", "/admin/players/0198-id", httpx.Response(204))

    listed = (await console.run("players", ["bad", "name"])).text
    assert api.requests[0].url.params["search"] == "bad name"
    assert r"| 0198-id | bad \<b\>name | shown | 2 | 2026-12-27 01:02:03 |" in listed

    assert "/unhide 0198-id" in (await console.run("hide", ["0198-id"])).text
    assert json.loads(api.requests[1].content) == {"hidden": True}
    assert "again" in (await console.run("unhide", ["0198-id"])).text
    assert json.loads(api.requests[2].content) == {"hidden": False}

    api.on("GET", "/admin/players", [])
    assert (await console.run("players", [])).text == "No players found."
