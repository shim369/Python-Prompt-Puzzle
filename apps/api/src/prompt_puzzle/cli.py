"""Operator commands: `uv run prompt-puzzle --help`.

Tenants and API keys are managed here until the admin API gains authentication (phase 6).
"""

import argparse
import asyncio
import sys
from collections.abc import Sequence
from datetime import timedelta

from prompt_puzzle.clock import utc_now
from prompt_puzzle.config import Settings
from prompt_puzzle.db.engine import create_engine
from prompt_puzzle.game import admin as game_admin
from prompt_puzzle.game.content import load_definitions
from prompt_puzzle.gateway import admin


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="prompt-puzzle")
    commands = parser.add_subparsers(dest="command", required=True)

    tenant = commands.add_parser("create-tenant", help="add a tenant")
    tenant.add_argument("name")
    tenant.add_argument("--requests-per-minute", type=int, default=60)
    tenant.add_argument("--tokens-per-day", type=int, default=100_000)

    for command, help_text in (("disable-tenant", "reject all its keys"), ("enable-tenant", "")):
        commands.add_parser(command, help=help_text).add_argument("name")

    key = commands.add_parser("create-key", help="issue an API key; it is shown only once")
    key.add_argument("tenant")
    key.add_argument("--name", default="default")
    key.add_argument("--requests-per-minute", type=int, default=30)
    key.add_argument("--expires-in-days", type=int, default=90, help="0 for no expiry")

    commands.add_parser(
        "setup-game", help="create the game's tenant and load puzzles.toml (safe to repeat)"
    )

    commands.add_parser("list-keys", help="list keys by prefix; keys themselves are not stored")
    commands.add_parser("revoke-key", help="revoke a key by its prefix").add_argument("prefix")
    return parser


async def _run(args: argparse.Namespace) -> None:
    engine = create_engine(Settings())
    out = sys.stdout
    try:
        match args.command:
            case "create-tenant":
                await admin.create_tenant(
                    engine,
                    args.name,
                    requests_per_minute=args.requests_per_minute,
                    tokens_per_day=args.tokens_per_day,
                )
                out.write(f"created tenant {args.name}\n")
            case "disable-tenant" | "enable-tenant":
                active = args.command == "enable-tenant"
                await admin.set_tenant_active(engine, args.name, active=active)
                out.write(f"{'enabled' if active else 'disabled'} tenant {args.name}\n")
            case "create-key":
                days = args.expires_in_days
                issued = await admin.issue_api_key(
                    engine,
                    args.tenant,
                    name=args.name,
                    requests_per_minute=args.requests_per_minute,
                    expires_in=timedelta(days=days) if days > 0 else None,
                    now=utc_now(),
                )
                expiry = issued.expires_at.isoformat() if issued.expires_at else "never"
                out.write(f"{issued.key}\n")
                sys.stderr.write(
                    f"Store this key now; it cannot be shown again. Expires: {expiry}\n"
                )
            case "list-keys":
                for key in await admin.list_api_keys(engine):
                    state = "revoked" if key.revoked_at else "active"
                    expiry = key.expires_at.date().isoformat() if key.expires_at else "never"
                    out.write(
                        f"{key.prefix}  {key.tenant}  {key.name}  {state}  expires {expiry}\n"
                    )
            case "setup-game":
                settings = Settings()
                created = await game_admin.ensure_game_tenant(engine, settings.game_tenant)
                report = await game_admin.sync_puzzles(engine, load_definitions())
                out.write(
                    f"game tenant {settings.game_tenant}: {'created' if created else 'ok'}; "
                    f"puzzles: {report.created} created, {report.updated} updated, "
                    f"{report.new_judge_versions} new judge prompt versions\n"
                )
            case "revoke-key":
                await admin.revoke_api_key(engine, args.prefix, now=utc_now())
                out.write(f"revoked {args.prefix}\n")
    finally:
        await engine.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        asyncio.run(_run(args))
    except admin.AdminError as error:
        sys.stderr.write(f"error: {error}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
