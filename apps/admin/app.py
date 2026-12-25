"""Prompt Lab: the admin console. Run with `uv run chainlit run app.py`.

Sign-in comes from Microsoft Entra ID in front of the app (Container Apps' built-in
authentication passes the signed-in name in X-MS-CLIENT-PRINCIPAL-NAME). Locally,
PP_ADMIN_LOCAL_OPERATOR stands in for it. Everything else goes through the admin API.
"""

import chainlit as cl
from starlette.datastructures import Headers

from prompt_puzzle_admin.client import AdminClient
from prompt_puzzle_admin.commands import BY_NAME, COMMANDS, Console, Expect, Reply, parse
from prompt_puzzle_admin.config import load_settings

SETTINGS = load_settings()
PRINCIPAL_HEADER = "x-ms-client-principal-name"


@cl.header_auth_callback
async def authenticate(headers: Headers) -> cl.User | None:
    name = headers.get(PRINCIPAL_HEADER, "").strip()
    if name:
        return cl.User(identifier=name[:100], metadata={"provider": "entra"})
    if SETTINGS.local_operator:
        return cl.User(identifier=SETTINGS.local_operator, metadata={"provider": "local"})
    return None


def _console() -> Console:
    console: Console = cl.user_session.get("console")
    return console


@cl.on_chat_start
async def start() -> None:
    user: cl.User = cl.user_session.get("user")
    client = AdminClient(SETTINGS.api_url, SETTINGS.api_key, operator=user.identifier)
    cl.user_session.set("console", Console(client))
    cl.user_session.set("expect", None)
    await cl.context.emitter.set_commands(
        [
            {
                "id": c.name,
                "description": c.description,
                "icon": c.icon,
                "button": False,
                "persistent": False,
                "selected": False,
            }
            for c in COMMANDS
        ]
    )
    await cl.Message(
        f"Signed in as **{user.identifier}**. Type `/` for commands, or `/help`."
    ).send()


@cl.on_chat_end
async def end() -> None:
    console = cl.user_session.get("console")
    if console is not None:
        await console.client.aclose()


@cl.on_message
async def on_message(message: cl.Message) -> None:
    console = _console()
    if message.command:
        parsed: tuple[str, list[str]] | None = (message.command, message.content.split())
    else:
        parsed = parse(message.content)
    expect: Expect | None = cl.user_session.get("expect")
    cl.user_session.set("expect", None)
    if parsed is None:
        if expect is None:
            await cl.Message("Commands start with `/`. Try `/help`.").send()
            return
        reply = await console.resume(expect, message.content)
    else:
        name, args = parsed
        command = BY_NAME.get(name)
        if command is not None and command.destructive and not await _confirm(name, args):
            await cl.Message("Cancelled.").send()
            return
        reply = await console.run(name, args)
    await _send(reply)


async def _confirm(name: str, args: list[str]) -> bool:
    answer = await cl.AskActionMessage(
        content=f"Really run `/{name} {' '.join(args)}`?",
        actions=[
            cl.Action(name="confirm", payload={"ok": True}, label="Yes, do it"),
            cl.Action(name="confirm", payload={"ok": False}, label="Cancel"),
        ],
        timeout=120,
    ).send()
    return bool(answer and answer.get("payload", {}).get("ok"))


async def _send(reply: Reply) -> None:
    cl.user_session.set("expect", reply.expect)
    await cl.Message(reply.text).send()
