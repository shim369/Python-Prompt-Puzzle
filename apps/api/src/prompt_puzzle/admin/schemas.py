"""Request and response bodies of the admin API. Inputs are bounded like every other input."""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from prompt_puzzle.game.content import MAX_PROMPT_TEMPLATE_CHARS, PuzzleDefinition


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PuzzleSummary(BaseModel):
    slug: str
    title: str
    difficulty: int
    sort_order: int
    published: bool
    llm_judged: bool
    system_version: int | None
    judge_version: int | None
    submissions: int
    updated_at: datetime


class PuzzleDetail(BaseModel):
    definition: PuzzleDefinition
    system_version: int | None
    judge_version: int | None
    submissions: int


class PublishChange(_In):
    published: bool


class PromptVersionOut(BaseModel):
    version: int
    body: str
    created_by: str | None
    created_at: datetime
    in_use: bool


class NewPromptVersion(_In):
    # An empty system prompt means none. A judge prompt cannot be empty.
    body: Annotated[
        str, StringConstraints(strip_whitespace=True, max_length=MAX_PROMPT_TEMPLATE_CHARS)
    ]


class LabRequest(_In):
    """One trial in the Prompt Lab. Nothing is recorded as a submission.

    For each prompt kind, give a stored version, a draft text, or neither for the one in use.
    An empty draft system prompt means none.
    """

    slug: Annotated[str, Field(pattern=r"^[a-z0-9-]{1,50}$")]
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    model: Annotated[str, Field(min_length=1, max_length=100)] = "default"
    judge_model: Annotated[str, Field(min_length=1, max_length=100)] = "default"
    system_version: Annotated[int | None, Field(ge=1)] = None
    system_prompt: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, max_length=MAX_PROMPT_TEMPLATE_CHARS),
    ] = None
    judge_version: Annotated[int | None, Field(ge=1)] = None
    judge_prompt: Annotated[
        str | None,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=MAX_PROMPT_TEMPLATE_CHARS
        ),
    ] = None

    @model_validator(mode="after")
    def _one_source_each(self) -> Self:
        if self.system_version is not None and self.system_prompt is not None:
            raise ValueError("give system_version or system_prompt, not both")
        if self.judge_version is not None and self.judge_prompt is not None:
            raise ValueError("give judge_version or judge_prompt, not both")
        return self


class LabResult(BaseModel):
    status: Literal["passed", "failed", "disqualified", "demo"]
    code: str
    reason: str
    output: str | None
    prompt_tokens: int
    llm_tokens: int
    model: str | None
    provider: str | None
    # None when a draft was tried, or when the puzzle has no such prompt.
    system_version: int | None
    judge_version: int | None


class PlayerOut(BaseModel):
    id: UUID
    nickname: str
    hidden: bool
    passed: int
    last_passed_at: datetime


class PlayerChange(_In):
    hidden: bool


class TenantOut(BaseModel):
    name: str
    active: bool
    requests_per_minute: int
    tokens_per_day: int
    active_keys: int


class NewTenant(_In):
    name: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,99}$")]
    requests_per_minute: Annotated[int, Field(ge=1, le=10_000)] = 60
    tokens_per_day: Annotated[int, Field(ge=1, le=100_000_000)] = 100_000


class TenantChange(_In):
    active: bool


class KeyOut(BaseModel):
    prefix: str
    tenant: str
    name: str
    created_at: datetime
    expires_at: datetime | None
    revoked_at: datetime | None
    is_admin: bool


class NewKey(_In):
    """Keys from the admin API always expire, and are never admin keys (those come from the
    CLI), so a leaked console cannot mint lasting or more powerful access."""

    name: Annotated[str, Field(min_length=1, max_length=100)] = "default"
    requests_per_minute: Annotated[int, Field(ge=1, le=10_000)] = 30
    expires_in_days: Annotated[int, Field(ge=1, le=365)] = 90


class IssuedKeyOut(BaseModel):
    key: str
    prefix: str
    expires_at: datetime | None


class UsageRow(BaseModel):
    tenant: str
    model: str
    requests: int
    errors: int
    demo: int
    prompt_tokens: int
    completion_tokens: int


class UpstreamUsage(BaseModel):
    """Today's use of an upstream's free tier, against the gateway's own limits."""

    provider: str
    requests_today: int
    requests_per_day: int
    tokens_today: int
    tokens_per_day: int
    requests_this_minute: int
    requests_per_minute: int


class UsageReport(BaseModel):
    since: datetime
    days: int
    rows: list[UsageRow]
    upstreams: list[UpstreamUsage]
    requests: int
    errors: int


class AuditEntryOut(BaseModel):
    created_at: datetime
    operator: str
    action: str
    target: str
    details: dict[str, object]
