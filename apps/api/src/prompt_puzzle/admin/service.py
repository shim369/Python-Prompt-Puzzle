"""What the admin API does: puzzles, prompt versions, the Prompt Lab, tenants, keys, usage.

Every change is written to the admin audit log: puzzle and prompt changes in the same
transaction, tenant and key changes (which reuse the CLI's functions) right after.

Prompt Lab runs go through GatewayService as the admin key's tenant, so the gateway's limits,
quotas, demo mode and audit log apply to them as to the game.
"""

from datetime import timedelta
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from prompt_puzzle.admin.auth import AdminPrincipal
from prompt_puzzle.admin.schemas import (
    AuditEntryOut,
    IssuedKeyOut,
    KeyOut,
    LabRequest,
    LabResult,
    NewKey,
    NewTenant,
    PlayerOut,
    PromptVersionOut,
    PuzzleDetail,
    PuzzleSummary,
    TenantOut,
    UpstreamUsage,
    UsageReport,
    UsageRow,
)
from prompt_puzzle.clock import Clock
from prompt_puzzle.db.models import (
    AdminAuditLog,
    ApiKey,
    AuditLog,
    Player,
    PromptVersion,
    Puzzle,
    RateCounter,
    Submission,
    Tenant,
)
from prompt_puzzle.game.admin import (
    PromptKind,
    add_prompt_version,
    latest_prompt,
    read_definition,
    write_puzzle,
)
from prompt_puzzle.game.content import PuzzleDefinition
from prompt_puzzle.gateway import admin as gateway_admin
from prompt_puzzle.gateway.errors import GatewayError
from prompt_puzzle.gateway.limits import UpstreamLimits, day_start, minute_start, tokens_used_since
from prompt_puzzle.gateway.service import GatewayService
from prompt_puzzle.providers import ChatRequest, ChatResult
from prompt_puzzle.scoring.attempt import Task, run_attempt
from prompt_puzzle.scoring.cheat import contains_answer
from prompt_puzzle.scoring.rules import Rule
from prompt_puzzle.scoring.tokens import count_tokens

_RULE = TypeAdapter[Rule](Rule)
MAX_LAB_OUTPUT_CHARS = 2_000


def not_found(what: str) -> GatewayError:
    return GatewayError(404, "not_found_error", "not_found", f"{what} not found")


def conflict(code: str, message: str) -> GatewayError:
    return GatewayError(409, "conflict_error", code, message)


class AdminService:
    def __init__(
        self,
        engine: AsyncEngine,
        gateway: GatewayService,
        clock: Clock,
        *,
        game_tenant: str,
        upstreams: dict[str, UpstreamLimits],
    ) -> None:
        self._engine = engine
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)
        self._gateway = gateway
        self._clock = clock
        self._game_tenant = game_tenant
        self._upstreams = upstreams

    # Puzzles

    async def list_puzzles(self) -> list[PuzzleSummary]:
        async with self._sessions() as session:
            puzzles = (await session.scalars(select(Puzzle).order_by(Puzzle.sort_order))).all()
            counts = await self._submission_counts(session)
            summaries = []
            for puzzle in puzzles:
                system = await latest_prompt(session, puzzle, "system")
                judge = await latest_prompt(session, puzzle, "judge")
                summaries.append(
                    PuzzleSummary(
                        slug=puzzle.slug,
                        title=puzzle.texts["en"]["title"],
                        difficulty=puzzle.difficulty,
                        sort_order=puzzle.sort_order,
                        published=puzzle.published,
                        llm_judged=puzzle.llm_judged,
                        system_version=_in_use(system),
                        judge_version=judge.version if judge and puzzle.llm_judged else None,
                        submissions=counts.get(puzzle.id, 0),
                        updated_at=puzzle.updated_at,
                    )
                )
            return summaries

    async def get_puzzle(self, slug: str) -> PuzzleDetail:
        async with self._sessions() as session:
            puzzle = await self._puzzle(session, slug)
            return await self._detail(session, puzzle)

    async def create_puzzle(
        self, admin: AdminPrincipal, definition: PuzzleDefinition
    ) -> PuzzleDetail:
        async with self._sessions.begin() as session:
            if await session.scalar(select(Puzzle.id).where(Puzzle.slug == definition.slug)):
                raise conflict("puzzle_exists", f"puzzle {definition.slug!r} already exists")
            puzzle = Puzzle(slug=definition.slug)
            session.add(puzzle)
            await write_puzzle(session, puzzle, definition, operator=admin.operator)
            self._audit(session, admin, "puzzle.create", definition.slug)
            return await self._detail(session, puzzle)

    async def update_puzzle(
        self, admin: AdminPrincipal, slug: str, definition: PuzzleDefinition
    ) -> PuzzleDetail:
        if definition.slug != slug:
            raise GatewayError(
                400, "invalid_request_error", "slug_mismatch", "the slug cannot be changed"
            )
        async with self._sessions.begin() as session:
            puzzle = await self._puzzle(session, slug)
            added = await write_puzzle(session, puzzle, definition, operator=admin.operator)
            self._audit(session, admin, "puzzle.update", slug, new_prompt_versions=added)
            return await self._detail(session, puzzle)

    async def set_published(
        self, admin: AdminPrincipal, slug: str, published: bool
    ) -> PuzzleDetail:
        async with self._sessions.begin() as session:
            puzzle = await self._puzzle(session, slug)
            puzzle.published = published
            puzzle.updated_at = func.now()
            action = "puzzle.publish" if published else "puzzle.unpublish"
            self._audit(session, admin, action, slug)
            await session.flush()
            await session.refresh(puzzle)
            return await self._detail(session, puzzle)

    async def delete_puzzle(self, admin: AdminPrincipal, slug: str) -> None:
        """Only puzzles nobody has played: records and rankings must not lose their puzzle."""
        async with self._sessions.begin() as session:
            puzzle = await self._puzzle(session, slug)
            if await session.scalar(
                select(Submission.id).where(Submission.puzzle_id == puzzle.id).limit(1)
            ):
                raise conflict(
                    "puzzle_has_submissions", "the puzzle has been played; unpublish it instead"
                )
            await session.execute(delete(PromptVersion).where(PromptVersion.puzzle_id == puzzle.id))
            await session.delete(puzzle)
            self._audit(session, admin, "puzzle.delete", slug)

    # Prompt versions

    async def list_prompts(self, slug: str, kind: PromptKind) -> list[PromptVersionOut]:
        async with self._sessions() as session:
            puzzle = await self._puzzle(session, slug)
            versions = (
                await session.scalars(
                    select(PromptVersion)
                    .where(PromptVersion.puzzle_id == puzzle.id, PromptVersion.kind == kind)
                    .order_by(PromptVersion.version.desc())
                )
            ).all()
        in_use = (
            versions[0].version if versions and (kind == "system" or puzzle.llm_judged) else None
        )
        return [
            PromptVersionOut(
                version=v.version,
                body=v.body,
                created_by=v.created_by,
                created_at=v.created_at,
                in_use=v.version == in_use,
            )
            for v in versions
        ]

    async def add_prompt(
        self,
        admin: AdminPrincipal,
        slug: str,
        kind: PromptKind,
        body: str,
        *,
        action: str = "prompt.add",
        **details: object,
    ) -> list[PromptVersionOut]:
        """A judge version also turns grading on for the puzzle."""
        if kind == "judge" and not body:
            raise GatewayError(
                400, "invalid_request_error", "empty_prompt", "a judge prompt cannot be empty"
            )
        async with self._sessions.begin() as session:
            puzzle = await self._puzzle(session, slug)
            if kind == "system" and not body and await latest_prompt(session, puzzle, kind) is None:
                return []
            added = await add_prompt_version(session, puzzle, kind, body, operator=admin.operator)
            if kind == "judge" and not puzzle.llm_judged:
                puzzle.llm_judged = True
                added = 1
            if added:
                puzzle.updated_at = func.now()
                self._audit(session, admin, action, slug, kind=kind, **details)
        return await self.list_prompts(slug, kind)

    async def restore_prompt(
        self, admin: AdminPrincipal, slug: str, kind: PromptKind, version: int
    ) -> list[PromptVersionOut]:
        """Roll back by adding a copy of an earlier version, so history only grows."""
        async with self._sessions() as session:
            puzzle = await self._puzzle(session, slug)
            old = await session.scalar(
                select(PromptVersion).where(
                    PromptVersion.puzzle_id == puzzle.id,
                    PromptVersion.kind == kind,
                    PromptVersion.version == version,
                )
            )
        if old is None:
            raise not_found(f"{kind} prompt version {version}")
        return await self.add_prompt(
            admin, slug, kind, old.body, action="prompt.restore", restored=version
        )

    # Prompt Lab

    async def lab(self, admin: AdminPrincipal, request: LabRequest) -> LabResult:
        async with self._sessions() as session:
            puzzle = await self._puzzle(session, request.slug)
            system_body, system_version = await self._lab_prompt(
                session, puzzle, "system", request.system_version, request.system_prompt
            )
            judge_body, judge_version = await self._lab_prompt(
                session, puzzle, "judge", request.judge_version, request.judge_prompt
            )
        tokens = count_tokens(request.prompt)
        versions = {"system_version": system_version, "judge_version": judge_version}
        if contains_answer(request.prompt, puzzle.reference_answers):
            return LabResult(
                status="disqualified",
                code="contains_answer",
                reason="The prompt contains the answer.",
                output=None,
                prompt_tokens=tokens,
                llm_tokens=0,
                model=None,
                provider=None,
                **versions,
            )
        task = Task(
            puzzle_input=puzzle.input_text,
            rule=_RULE.validate_python(puzzle.rule),
            max_tokens=puzzle.max_tokens,
            runs=puzzle.runs,
            judge_prompt=judge_body,
            system_prompt=system_body or None,
        )

        async def complete(chat: ChatRequest) -> ChatResult:
            return await self._gateway.complete(admin.principal, chat)

        scored = await run_attempt(
            complete, task, request.prompt, model=request.model, judge_model=request.judge_model
        )
        output = scored.result.content[:MAX_LAB_OUTPUT_CHARS]
        common = {
            "output": output,
            "prompt_tokens": tokens,
            "llm_tokens": scored.llm_tokens,
            "model": scored.result.model,
            "provider": scored.result.provider,
        }
        if scored.verdict is None:
            return LabResult(
                status="demo",
                code="demo_mode",
                reason="The gateway answered from demo mode.",
                **common,
                **versions,
            )
        return LabResult(
            status="passed" if scored.verdict.passed else "failed",
            code=scored.verdict.code,
            reason=scored.verdict.reason,
            **common,
            **versions,
        )

    def models(self) -> list[str]:
        return self._gateway.models()

    # Tenants and keys

    async def list_players(self, search: str, limit: int) -> list[PlayerOut]:
        passed = (
            select(
                Submission.player_id,
                func.count().label("count"),
                func.max(Submission.created_at).label("last_at"),
            )
            .where(Submission.status == "passed")
            .group_by(Submission.player_id)
            .subquery()
        )
        statement = (
            select(Player, passed.c.count, passed.c.last_at)
            .join(passed, passed.c.player_id == Player.id)
            .where(Player.nickname.icontains(search, autoescape=True))
            .order_by(passed.c.last_at.desc(), Player.id)
            .limit(limit)
        )
        async with self._sessions() as session:
            rows = (await session.execute(statement)).all()
        return [
            PlayerOut(
                id=player.id,
                nickname=player.nickname,
                hidden=player.is_hidden,
                passed=count,
                last_passed_at=last_at,
            )
            for player, count, last_at in rows
        ]

    async def set_player_hidden(self, admin: AdminPrincipal, player_id: UUID, hidden: bool) -> None:
        async with self._sessions.begin() as session:
            player = await session.get(Player, player_id)
            if player is None:
                raise not_found("player")
            player.is_hidden = hidden
            # The ID only: nicknames are not copied into the log.
            action = "player.hide" if hidden else "player.unhide"
            self._audit(session, admin, action, str(player_id))

    async def list_tenants(self) -> list[TenantOut]:
        now = self._clock()
        active_keys = (
            select(ApiKey.tenant_id, func.count().label("n"))
            .where(
                ApiKey.revoked_at.is_(None),
                (ApiKey.expires_at.is_(None)) | (ApiKey.expires_at > now),
            )
            .group_by(ApiKey.tenant_id)
            .subquery()
        )
        statement = (
            select(Tenant, func.coalesce(active_keys.c.n, 0))
            .outerjoin(active_keys, active_keys.c.tenant_id == Tenant.id)
            .order_by(Tenant.name)
        )
        async with self._sessions() as session:
            rows = (await session.execute(statement)).all()
        return [
            TenantOut(
                name=t.name,
                active=t.is_active,
                requests_per_minute=t.requests_per_minute,
                tokens_per_day=t.tokens_per_day,
                active_keys=n,
            )
            for t, n in rows
        ]

    async def create_tenant(self, admin: AdminPrincipal, body: NewTenant) -> None:
        try:
            await gateway_admin.create_tenant(
                self._engine,
                body.name,
                requests_per_minute=body.requests_per_minute,
                tokens_per_day=body.tokens_per_day,
            )
        except gateway_admin.AdminError as error:
            raise conflict("tenant_exists", str(error)) from None
        await self._audit_alone(admin, "tenant.create", body.name)

    async def set_tenant_active(self, admin: AdminPrincipal, name: str, active: bool) -> None:
        if name == self._game_tenant and not active:
            raise conflict("game_tenant", "disabling the game's tenant would stop the game")
        if name == await self._tenant_of(admin) and not active:
            raise conflict("own_tenant", "this would lock out the key in use")
        try:
            await gateway_admin.set_tenant_active(self._engine, name, active=active)
        except gateway_admin.AdminError:
            raise not_found(f"tenant {name!r}") from None
        await self._audit_alone(admin, "tenant.enable" if active else "tenant.disable", name)

    async def list_keys(self) -> list[KeyOut]:
        return [
            KeyOut(
                prefix=k.prefix,
                tenant=k.tenant,
                name=k.name,
                created_at=k.created_at,
                expires_at=k.expires_at,
                revoked_at=k.revoked_at,
                is_admin=k.is_admin,
            )
            for k in await gateway_admin.list_api_keys(self._engine)
        ]

    async def issue_key(self, admin: AdminPrincipal, tenant: str, body: NewKey) -> IssuedKeyOut:
        if tenant == self._game_tenant:
            raise conflict("game_tenant", "the game's tenant needs no keys")
        try:
            issued = await gateway_admin.issue_api_key(
                self._engine,
                tenant,
                name=body.name,
                requests_per_minute=body.requests_per_minute,
                expires_in=timedelta(days=body.expires_in_days),
                now=self._clock(),
            )
        except gateway_admin.AdminError:
            raise not_found(f"tenant {tenant!r}") from None
        await self._audit_alone(admin, "key.issue", tenant, prefix=issued.prefix, name=body.name)
        return IssuedKeyOut(key=issued.key, prefix=issued.prefix, expires_at=issued.expires_at)

    async def revoke_key(self, admin: AdminPrincipal, prefix: str) -> None:
        if prefix == admin.key_prefix:
            raise conflict("own_key", "this is the key in use")
        async with self._sessions() as session:
            tenant = await session.scalar(
                select(Tenant.name)
                .join(ApiKey, ApiKey.tenant_id == Tenant.id)
                .where(ApiKey.prefix == prefix)
            )
        if tenant is None:
            raise not_found(f"key {prefix!r}")
        if tenant == self._game_tenant:
            raise conflict("game_tenant", "revoking the game's key would stop the game")
        try:
            await gateway_admin.revoke_api_key(self._engine, prefix, now=self._clock())
        except gateway_admin.AdminError as error:
            raise conflict("ambiguous_prefix", str(error)) from None
        await self._audit_alone(admin, "key.revoke", tenant, prefix=prefix)

    # Usage and audit

    async def usage(self, days: int) -> UsageReport:
        now = self._clock()
        today = day_start(now)
        since = today - timedelta(days=days - 1)
        errors = func.count().filter(AuditLog.status != "ok")
        statement = (
            select(
                Tenant.name,
                AuditLog.model,
                func.count(),
                errors,
                func.count().filter(AuditLog.provider == "mock"),
                func.coalesce(func.sum(AuditLog.prompt_tokens), 0),
                func.coalesce(func.sum(AuditLog.completion_tokens), 0),
            )
            .join(Tenant, Tenant.id == AuditLog.tenant_id)
            .where(AuditLog.created_at >= since)
            .group_by(Tenant.name, AuditLog.model)
            .order_by(Tenant.name, AuditLog.model)
        )
        async with self._engine.connect() as connection:
            rows = [
                UsageRow(
                    tenant=tenant,
                    model=model,
                    requests=requests,
                    errors=failed,
                    demo=demo,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                )
                for tenant, model, requests, failed, demo, prompt_tokens, completion_tokens in (
                    await connection.execute(statement)
                )
            ]
            upstreams = []
            for provider, limits in self._upstreams.items():
                day, minute = f"upstream:{provider}:day", f"upstream:{provider}:minute"
                counter_rows = await connection.execute(
                    select(RateCounter.scope, RateCounter.hits).where(
                        or_(
                            and_(RateCounter.scope == day, RateCounter.window_start == today),
                            and_(
                                RateCounter.scope == minute,
                                RateCounter.window_start == minute_start(now),
                            ),
                        )
                    )
                )
                counters: dict[str, int] = dict(counter_rows.all())
                upstreams.append(
                    UpstreamUsage(
                        provider=provider,
                        requests_today=counters.get(day, 0),
                        requests_per_day=limits.requests_per_day,
                        tokens_today=await tokens_used_since(
                            self._engine, today, provider=provider
                        ),
                        tokens_per_day=limits.tokens_per_day,
                        requests_this_minute=counters.get(minute, 0),
                        requests_per_minute=limits.requests_per_minute,
                    )
                )
        return UsageReport(
            since=since,
            days=days,
            rows=rows,
            upstreams=upstreams,
            requests=sum(r.requests for r in rows),
            errors=sum(r.errors for r in rows),
        )

    async def audit_log(self, limit: int) -> list[AuditEntryOut]:
        async with self._sessions() as session:
            entries = (
                await session.scalars(
                    select(AdminAuditLog)
                    .order_by(AdminAuditLog.created_at.desc(), AdminAuditLog.id.desc())
                    .limit(limit)
                )
            ).all()
        return [
            AuditEntryOut(
                created_at=e.created_at,
                operator=e.operator,
                action=e.action,
                target=e.target,
                details=e.details,
            )
            for e in entries
        ]

    # Internals

    async def _puzzle(self, session: AsyncSession, slug: str) -> Puzzle:
        puzzle = await session.scalar(select(Puzzle).where(Puzzle.slug == slug))
        if puzzle is None:
            raise not_found(f"puzzle {slug!r}")
        return puzzle

    async def _detail(self, session: AsyncSession, puzzle: Puzzle) -> PuzzleDetail:
        system = await latest_prompt(session, puzzle, "system")
        judge = await latest_prompt(session, puzzle, "judge")
        count = await session.scalar(
            select(func.count()).select_from(Submission).where(Submission.puzzle_id == puzzle.id)
        )
        return PuzzleDetail(
            definition=await read_definition(session, puzzle),
            system_version=_in_use(system),
            judge_version=judge.version if judge and puzzle.llm_judged else None,
            submissions=int(count or 0),
        )

    async def _submission_counts(self, session: AsyncSession) -> dict[UUID, int]:
        rows = await session.execute(
            select(Submission.puzzle_id, func.count()).group_by(Submission.puzzle_id)
        )
        return dict(rows.all())

    async def _lab_prompt(
        self,
        session: AsyncSession,
        puzzle: Puzzle,
        kind: PromptKind,
        version: int | None,
        draft: str | None,
    ) -> tuple[str | None, int | None]:
        """The text to try and the version it came from (None for drafts)."""
        if draft is not None:
            return draft or None, None
        if version is not None:
            row = await session.scalar(
                select(PromptVersion).where(
                    PromptVersion.puzzle_id == puzzle.id,
                    PromptVersion.kind == kind,
                    PromptVersion.version == version,
                )
            )
            if row is None:
                raise not_found(f"{kind} prompt version {version}")
            return row.body or None, row.version
        if kind == "judge" and not puzzle.llm_judged:
            return None, None
        latest = await latest_prompt(session, puzzle, kind)
        if latest is None or not latest.body:
            return None, None
        return latest.body, latest.version

    async def _tenant_of(self, admin: AdminPrincipal) -> str | None:
        async with self._sessions() as session:
            return await session.scalar(
                select(Tenant.name).where(Tenant.id == admin.principal.tenant_id)
            )

    def _audit(
        self,
        session: AsyncSession,
        admin: AdminPrincipal,
        action: str,
        target: str,
        **details: object,
    ) -> None:
        session.add(
            AdminAuditLog(
                created_at=self._clock(),
                api_key_id=admin.principal.api_key_id,
                operator=admin.operator,
                action=action,
                target=target,
                details=details,
            )
        )

    async def _audit_alone(
        self, admin: AdminPrincipal, action: str, target: str, **details: object
    ) -> None:
        async with self._sessions.begin() as session:
            self._audit(session, admin, action, target, **details)


def _in_use(system: PromptVersion | None) -> int | None:
    """The system version in use, or None when there is none or it is empty."""
    return system.version if system and system.body else None
