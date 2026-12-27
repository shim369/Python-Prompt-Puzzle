"""Console commands, independent of Chainlit so that they can be tested on their own.

A command either answers at once or asks for one more message (a TOML definition, a prompt
text, or the player's prompt for the Prompt Lab); `Reply.expect` says which.
"""

import inspect
import itertools
import tomllib
from dataclasses import dataclass, field
from typing import Any, Literal, cast

import tomli_w

from prompt_puzzle_admin import render
from prompt_puzzle_admin.client import AdminApiError, AdminClient, Json, PromptKind

MAX_INPUT_CHARS = 20_000
MAX_LAB_RUNS = 12
RESULT_MARKS = {
    "passed": "✅ passed",
    "failed": "❌ failed",
    "disqualified": "🚫 disqualified",
    "demo": "💤 demo",
}


@dataclass(frozen=True)
class Command:
    name: str
    usage: str
    description: str
    icon: str
    destructive: bool = False


COMMANDS = (
    Command("help", "/help", "List the commands", "circle-help"),
    Command("puzzles", "/puzzles", "List puzzles with their prompt versions", "list"),
    Command("show", "/show <slug>", "Show a puzzle as TOML", "file-text"),
    Command("new", "/new", "Create a puzzle from TOML", "file-plus"),
    Command("edit", "/edit <slug>", "Replace a puzzle's definition with TOML", "pencil"),
    Command("publish", "/publish <slug>", "Show a puzzle in the game", "eye"),
    Command("unpublish", "/unpublish <slug>", "Hide a puzzle from the game", "eye-off"),
    Command("delete", "/delete <slug>", "Delete a puzzle nobody has played", "trash-2", True),
    Command("prompts", "/prompts <slug> <system|judge>", "Prompt versions and changes", "history"),
    Command("diff", "/diff <slug> <system|judge> <a> <b>", "Compare two versions", "git-compare"),
    Command("prompt", "/prompt <slug> <system|judge>", "Save a new prompt version", "save"),
    Command(
        "restore", "/restore <slug> <system|judge> <version>", "Roll back to a version", "undo-2"
    ),
    Command(
        "draft", "/draft <slug> <system|judge>", "Keep a draft prompt for the lab", "notebook-pen"
    ),
    Command(
        "lab",
        "/lab <slug> [models=a,b] [system=current,draft,1] [judge=current,draft,1]",
        "Try a player prompt across models and prompt versions",
        "flask-conical",
    ),
    Command("models", "/models", "List the gateway's model names", "cpu"),
    Command("usage", "/usage [days]", "Tokens, errors and free-tier use", "gauge"),
    Command("players", "/players [nickname]", "Find players in the rankings", "users"),
    Command("hide", "/hide <player-id>", "Keep a player out of the rankings", "user-x"),
    Command("unhide", "/unhide <player-id>", "Show a hidden player again", "user-check"),
    Command("tenants", "/tenants", "List tenants", "building-2"),
    Command("tenant-new", "/tenant-new <name> [rpm] [tokens/day]", "Add a tenant", "building"),
    Command("tenant-enable", "/tenant-enable <name>", "Accept the tenant's keys again", "power"),
    Command(
        "tenant-disable",
        "/tenant-disable <name>",
        "Reject all the tenant's keys",
        "power-off",
        True,
    ),
    Command("keys", "/keys", "List API keys by prefix", "key-round"),
    Command("key-new", "/key-new <tenant> [name] [days]", "Issue an API key", "key"),
    Command("revoke", "/revoke <prefix>", "Revoke an API key", "ban", True),
    Command("audit", "/audit [count]", "Recent admin changes", "scroll-text"),
)
BY_NAME = {c.name: c for c in COMMANDS}


class UsageError(Exception):
    pass


@dataclass(frozen=True)
class Expect:
    """The next message is input for this command."""

    action: Literal["new", "edit", "prompt", "draft", "lab"]
    args: tuple[str, ...]


@dataclass(frozen=True)
class Reply:
    text: str
    expect: Expect | None = None


def parse(message: str, selected: str | None = None) -> tuple[str, list[str]] | None:
    """`/name args...` as (name, args); None when the message is not a command.

    `selected` is the command picked from the menu, whose message holds only the arguments. If
    the command is typed out as well, what was typed counts.
    """
    message = message.strip()
    if not message.startswith("/"):
        return (selected, message.split()) if selected else None
    words = message[1:].split()
    if not words:
        return "", []
    return words[0].lower(), words[1:]


@dataclass
class Console:
    client: AdminClient
    # Draft prompts for the lab, by (slug, kind). They live only in this chat.
    drafts: dict[tuple[str, str], str] = field(default_factory=dict)

    async def run(self, name: str, args: list[str]) -> Reply:
        command = BY_NAME.get(name)
        if command is None:
            return Reply(f"Unknown command `/{render.text(name)}`. Try `/help`.")
        handler = getattr(self, "_" + name.replace("-", "_"))
        try:
            inspect.signature(handler).bind(*args)
        except TypeError:
            return Reply(f"Usage: `{command.usage}`")
        try:
            return cast(Reply, await handler(*args))
        except UsageError as error:
            return Reply(f"{error}\n\nUsage: `{command.usage}`")
        except AdminApiError as error:
            return _failure(error)

    async def resume(self, expect: Expect, message: str) -> Reply:
        if len(message) > MAX_INPUT_CHARS:
            return Reply(
                f"That is longer than {MAX_INPUT_CHARS:,} characters; nothing was changed."
            )
        try:
            match expect.action:
                case "new":
                    detail = await self.client.create_puzzle(_from_toml(message))
                    return Reply(
                        f"Created `{render.text(detail['definition']['slug'])}`.\n\n"
                        + _detail(detail)
                    )
                case "edit":
                    (slug,) = expect.args
                    detail = await self.client.update_puzzle(slug, _from_toml(message))
                    return Reply(f"Saved `{render.text(slug)}`.\n\n" + _detail(detail))
                case "prompt":
                    slug, kind = expect.args
                    versions = await self.client.add_prompt(slug, _kind(kind), _unfence(message))
                    return Reply(_versions(slug, kind, versions))
                case "draft":
                    slug, kind = expect.args
                    self.drafts[(slug, kind)] = _unfence(message)
                    return Reply(
                        f"Kept a draft {kind} prompt for `{render.text(slug)}`. "
                        f"Use it with `/lab {slug} {kind}=draft`."
                    )
                case "lab":
                    return await self._run_lab(expect.args, message.strip())
        except UsageError as error:
            return Reply(str(error))
        except AdminApiError as error:
            return _failure(error)

    # Puzzles

    async def _help(self) -> Reply:
        rows = [
            (f"`{c.usage}`", c.description + (" (asks first)" if c.destructive else ""))
            for c in COMMANDS
        ]
        lines = ["| Command | What it does |", "| --- | --- |"]
        lines += [f"| {usage} | {render.text(text)} |" for usage, text in rows]
        return Reply("\n".join(lines))

    async def _puzzles(self) -> Reply:
        puzzles = await self.client.puzzles()
        return Reply(
            render.table(
                ["Slug", "Title", "Published", "Grader", "System v", "Judge v", "Submissions"],
                [
                    (
                        p["slug"],
                        p["title"],
                        "yes" if p["published"] else "no",
                        "AI" if p["llm_judged"] else "rule",
                        p["system_version"],
                        p["judge_version"],
                        p["submissions"],
                    )
                    for p in puzzles
                ],
            )
        )

    async def _show(self, slug: str) -> Reply:
        return Reply(_detail(await self.client.puzzle(slug)))

    async def _new(self) -> Reply:
        return Reply("Send the new puzzle as TOML, like the output of `/show`.", Expect("new", ()))

    async def _edit(self, slug: str) -> Reply:
        detail = await self.client.puzzle(slug)
        return Reply(
            "Send the whole definition back as TOML, edited. Changed prompts become new "
            "versions; the slug cannot change.\n\n"
            + render.code(_to_toml(detail["definition"]), "toml"),
            Expect("edit", (slug,)),
        )

    async def _publish(self, slug: str) -> Reply:
        await self.client.set_published(slug, True)
        return Reply(f"`{render.text(slug)}` is published.")

    async def _unpublish(self, slug: str) -> Reply:
        await self.client.set_published(slug, False)
        return Reply(f"`{render.text(slug)}` is hidden from the game.")

    async def _delete(self, slug: str) -> Reply:
        await self.client.delete_puzzle(slug)
        return Reply(f"Deleted `{render.text(slug)}`.")

    # Prompt versions

    async def _prompts(self, slug: str, kind: str) -> Reply:
        return Reply(_versions(slug, kind, await self.client.prompts(slug, _kind(kind))))

    async def _diff(self, slug: str, kind: str, a: str, b: str) -> Reply:
        bodies = {v["version"]: v["body"] for v in await self.client.prompts(slug, _kind(kind))}
        old, new = _version(a), _version(b)
        if old not in bodies or new not in bodies:
            raise UsageError(f"Versions available: {', '.join(map(str, sorted(bodies)))}")
        return Reply(render.diff(bodies[old], bodies[new], f"v{old}", f"v{new}"))

    async def _prompt(self, slug: str, kind: str) -> Reply:
        _kind(kind)
        await self.client.puzzle(slug)
        hint = " An empty code block removes the system prompt." if kind == "system" else ""
        return Reply(
            f"Send the new {kind} prompt for `{render.text(slug)}`. It is used from the next "
            f"submission.{hint}",
            Expect("prompt", (slug, kind)),
        )

    async def _restore(self, slug: str, kind: str, version: str) -> Reply:
        versions = await self.client.restore_prompt(slug, _kind(kind), _version(version))
        return Reply(
            f"Restored v{_version(version)} as v{versions[0]['version']}.\n\n"
            + _versions(slug, kind, versions)
        )

    async def _draft(self, slug: str, kind: str) -> Reply:
        _kind(kind)
        await self.client.puzzle(slug)
        return Reply(
            f"Send the draft {kind} prompt. It is not saved; `/lab` can try it.",
            Expect("draft", (slug, kind)),
        )

    # Prompt Lab

    async def _lab(self, slug: str, *options: str) -> Reply:
        runs = self._lab_runs(slug, options)
        await self.client.puzzle(slug)
        return Reply(
            f"Send the player's prompt. It will run {len(runs)} time(s) through the gateway, "
            "using the console's tenant and the shared free tier.",
            Expect("lab", (slug, *options)),
        )

    def _lab_runs(self, slug: str, options: tuple[str, ...] | list[str]) -> list[dict[str, Any]]:
        choices = {"models": ["default"], "system": ["current"], "judge": ["current"]}
        for option in options:
            key, sep, value = option.partition("=")
            if not sep or key not in choices or not value:
                raise UsageError(f"Unknown option `{render.text(option)}`.")
            choices[key] = [v for v in value.split(",") if v]
        runs = []
        for model, system, judge in itertools.product(
            choices["models"], choices["system"], choices["judge"]
        ):
            run: dict[str, Any] = {"slug": slug, "model": model, "judge_model": model}
            run |= self._selector(slug, "system", system)
            run |= self._selector(slug, "judge", judge)
            runs.append(run)
        if len(runs) > MAX_LAB_RUNS:
            raise UsageError(f"That is {len(runs)} runs; the limit is {MAX_LAB_RUNS}.")
        return runs

    def _selector(self, slug: str, kind: str, value: str) -> dict[str, Any]:
        if value == "current":
            return {}
        if value == "draft":
            if (slug, kind) not in self.drafts:
                raise UsageError(f"No draft {kind} prompt. Make one with `/draft {slug} {kind}`.")
            return {f"{kind}_prompt": self.drafts[(slug, kind)]}
        if value == "none" and kind == "system":
            return {"system_prompt": ""}
        return {f"{kind}_version": _version(value)}

    async def _run_lab(self, args: tuple[str, ...], prompt: str) -> Reply:
        slug, *options = args
        if not prompt:
            return Reply("The prompt is empty; nothing was run.")
        rows = []
        for run in self._lab_runs(slug, options):
            label_system = _label(run, "system")
            label_judge = _label(run, "judge")
            try:
                result = await self.client.lab(run | {"prompt": prompt})
            except AdminApiError as error:
                rows.append(
                    (
                        run["model"],
                        label_system,
                        label_judge,
                        f"error: {error.code}",
                        "-",
                        "-",
                        error.message,
                    )
                )
                continue
            rows.append(
                (
                    run["model"],
                    _version_label(result["system_version"], label_system),
                    _version_label(result["judge_version"], label_judge),
                    RESULT_MARKS.get(result["status"], result["status"]) + f" ({result['code']})",
                    result["prompt_tokens"],
                    result["llm_tokens"],
                    result["output"] or result["reason"],
                )
            )
        return Reply(
            f"**{render.text(slug)}**: {render.text(prompt)}\n\n"
            + render.table(
                ["Model", "System", "Judge", "Result", "Tokens", "LLM tokens", "Output"], rows
            )
        )

    async def _models(self) -> Reply:
        return Reply(", ".join(f"`{render.text(m)}`" for m in await self.client.models()))

    # Tenants, keys, usage, audit

    async def _usage(self, days: str = "7") -> Reply:
        report = await self.client.usage(_number(days, "days"))
        rate = report["errors"] / report["requests"] if report["requests"] else 0
        parts = [
            f"Since {render.text(report['since'][:10])}: {report['requests']:,} requests, "
            f"{report['errors']:,} errors ({rate:.1%}).",
            render.table(
                ["Tenant", "Model", "Requests", "Errors", "Demo", "Tokens in", "Tokens out"],
                [
                    (
                        r["tenant"],
                        r["model"],
                        r["requests"],
                        r["errors"],
                        r["demo"],
                        f"{r['prompt_tokens']:,}",
                        f"{r['completion_tokens']:,}",
                    )
                    for r in report["rows"]
                ],
            ),
        ]
        if report["upstreams"]:
            parts.append(
                "Free tier today (the gateway switches to demo mode at these limits):\n\n"
                + render.table(
                    ["Provider", "Requests today", "Tokens today", "This minute"],
                    [
                        (
                            u["provider"],
                            _share(u["requests_today"], u["requests_per_day"]),
                            _share(u["tokens_today"], u["tokens_per_day"]),
                            _share(u["requests_this_minute"], u["requests_per_minute"]),
                        )
                        for u in report["upstreams"]
                    ],
                )
            )
        return Reply("\n\n".join(parts))

    async def _players(self, *words: str) -> Reply:
        players = await self.client.players(" ".join(words))
        if not players:
            return Reply("No players found.")
        return Reply(
            render.table(
                ["Player ID", "Nickname", "State", "Passed", "Last success"],
                [
                    (
                        p["id"],
                        p["nickname"],
                        "hidden" if p["hidden"] else "shown",
                        p["passed"],
                        p["last_passed_at"][:19].replace("T", " "),
                    )
                    for p in players
                ],
            )
        )

    async def _hide(self, player_id: str) -> Reply:
        await self.client.set_player_hidden(player_id, True)
        return Reply(f"Hidden from all rankings. Undo with `/unhide {render.text(player_id)}`.")

    async def _unhide(self, player_id: str) -> Reply:
        await self.client.set_player_hidden(player_id, False)
        return Reply("The player's records are in the rankings again.")

    async def _tenants(self) -> Reply:
        return Reply(
            render.table(
                ["Tenant", "Active", "Requests/min", "Tokens/day", "Active keys"],
                [
                    (
                        t["name"],
                        "yes" if t["active"] else "no",
                        t["requests_per_minute"],
                        f"{t['tokens_per_day']:,}",
                        t["active_keys"],
                    )
                    for t in await self.client.tenants()
                ],
            )
        )

    async def _tenant_new(self, name: str, rpm: str = "60", tokens: str = "100000") -> Reply:
        await self.client.create_tenant(name, _number(rpm, "rpm"), _number(tokens, "tokens/day"))
        return Reply(f"Created tenant `{render.text(name)}`.")

    async def _tenant_enable(self, name: str) -> Reply:
        await self.client.set_tenant_active(name, True)
        return Reply(f"Enabled `{render.text(name)}`.")

    async def _tenant_disable(self, name: str) -> Reply:
        await self.client.set_tenant_active(name, False)
        return Reply(f"Disabled `{render.text(name)}`: its keys are rejected.")

    async def _keys(self) -> Reply:
        return Reply(
            render.table(
                ["Prefix", "Tenant", "Name", "State", "Expires"],
                [
                    (
                        k["prefix"],
                        k["tenant"],
                        k["name"],
                        ("revoked" if k["revoked_at"] else "active")
                        + (" (admin)" if k["is_admin"] else ""),
                        (k["expires_at"] or "never")[:10],
                    )
                    for k in await self.client.keys()
                ],
            )
        )

    async def _key_new(self, tenant: str, name: str = "default", days: str = "90") -> Reply:
        issued = await self.client.issue_key(tenant, name, _number(days, "days"))
        expires = render.text(str(issued["expires_at"])[:10])
        return Reply(
            "Copy this key now; it is not shown again. The console keeps no chat history, so "
            f"it is gone once you leave this page. Expires {expires}.\n\n"
            + render.code(issued["key"])
        )

    async def _revoke(self, prefix: str) -> Reply:
        await self.client.revoke_key(prefix)
        return Reply(f"Revoked `{render.text(prefix)}`.")

    async def _audit(self, count: str = "20") -> Reply:
        entries = await self.client.audit(_number(count, "count"))
        return Reply(
            render.table(
                ["When", "Operator", "Action", "Target", "Details"],
                [
                    (
                        e["created_at"][:19].replace("T", " "),
                        e["operator"],
                        e["action"],
                        e["target"],
                        _details(e["details"]),
                    )
                    for e in entries
                ],
            )
        )


def _failure(error: AdminApiError) -> Reply:
    return Reply(f"**Not done** ({render.text(error.code)}): {render.text(error.message)}")


def _kind(value: str) -> PromptKind:
    if value not in ("system", "judge"):
        raise UsageError("The prompt kind is `system` or `judge`.")
    return cast(PromptKind, value)


def _version(value: str) -> int:
    return _number(value.removeprefix("v"), "version")


def _number(value: str, what: str) -> int:
    if not value.isdigit() or int(value) < 1:
        raise UsageError(f"The {what} must be a positive whole number.")
    return int(value)


def _label(run: dict[str, Any], kind: str) -> str:
    if f"{kind}_prompt" in run:
        return "none" if run[f"{kind}_prompt"] == "" else "draft"
    if f"{kind}_version" in run:
        return f"v{run[f'{kind}_version']}"
    return "current"


def _version_label(version: int | None, label: str) -> str:
    if label in {"draft", "none"}:
        return label
    return f"v{version}" if version else "none"


def _share(used: int, limit: int) -> str:
    return f"{used:,} / {limit:,} ({used / limit:.0%})" if limit else f"{used:,}"


def _details(details: dict[str, Any]) -> str:
    return ", ".join(f"{k}={v}" for k, v in details.items())


def _unfence(message: str) -> str:
    """The text inside a fenced code block, if the message is one; else the message."""
    stripped = message.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 2 and lines[-1].strip().startswith("```"):
            return "\n".join(lines[1:-1]).strip()
        if len(lines) == 1 and stripped.endswith("```") and len(stripped) >= 6:
            return stripped.strip("`").strip()
    return stripped


def _to_toml(definition: Json) -> str:
    """TOML has no null, so unset fields are left out."""
    return tomli_w.dumps(
        {k: v for k, v in definition.items() if v is not None}, multiline_strings=True
    )


def _from_toml(message: str) -> Json:
    try:
        data = tomllib.loads(_unfence(message))
    except tomllib.TOMLDecodeError as error:
        raise UsageError(f"That is not valid TOML: {render.text(error)}") from None
    puzzles = data.get("puzzles")
    if isinstance(puzzles, list):
        if len(puzzles) != 1:
            raise UsageError("Send one puzzle at a time.")
        return puzzles[0]
    return data


def _detail(detail: Json) -> str:
    definition = detail["definition"]
    state = "published" if definition["published"] else "hidden"
    title, slug = definition["texts"]["en"]["title"], definition["slug"]
    return (
        f"**{render.text(title)}** (`{render.text(slug)}`) · "
        f"{state} · {detail['submissions']} submissions · system "
        f"{_version_label(detail['system_version'], 'current')} · judge "
        f"{_version_label(detail['judge_version'], 'current')}\n\n"
        + render.code(_to_toml(definition), "toml")
    )


def _versions(slug: str, kind: str, versions: list[Json]) -> str:
    if not versions:
        return f"`{render.text(slug)}` has no {kind} prompt."
    parts = [
        render.table(
            ["Version", "In use", "By", "Created", "Text"],
            [
                (
                    f"v{v['version']}",
                    "yes" if v["in_use"] else "",
                    v["created_by"] or "puzzles.toml",
                    v["created_at"][:19].replace("T", " "),
                    v["body"] or "(none)",
                )
                for v in versions
            ],
        )
    ]
    if len(versions) >= 2:
        newest, previous = versions[0], versions[1]
        parts.append(
            f"Changes from v{previous['version']} to v{newest['version']}:\n\n"
            + render.diff(
                previous["body"], newest["body"], f"v{previous['version']}", f"v{newest['version']}"
            )
        )
    return "\n\n".join(parts)
