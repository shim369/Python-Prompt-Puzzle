"""OpenAI-compatible HTTP endpoints."""

import json
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse

from prompt_puzzle.gateway.errors import GatewayError, error_body
from prompt_puzzle.gateway.keys import Principal, authenticate
from prompt_puzzle.gateway.schemas import (
    ChatCompletion,
    ChatCompletionChunk,
    ChatCompletionRequest,
    ModelCard,
    ModelList,
    new_completion_id,
)
from prompt_puzzle.gateway.service import GatewayService
from prompt_puzzle.providers import ChatChunk, UpstreamUnavailableError

logger = structlog.stdlib.get_logger(__name__)
router = APIRouter(prefix="/v1", tags=["gateway"])

PROVIDER_HEADER = "X-PP-Provider"


async def require_principal(request: Request) -> Principal:
    scheme, _, key = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not key:
        raise GatewayError(
            401,
            "authentication_error",
            "missing_api_key",
            "send the API key as 'Authorization: Bearer <key>'",
        )
    principal = await authenticate(request.app.state.engine, key, request.app.state.clock())
    if principal is None:
        raise GatewayError(
            401, "authentication_error", "invalid_api_key", "the API key is invalid or expired"
        )
    structlog.contextvars.bind_contextvars(tenant_id=str(principal.tenant_id))
    return principal


def get_service(request: Request) -> GatewayService:
    service: GatewayService = request.app.state.gateway
    return service


PrincipalDep = Annotated[Principal, Depends(require_principal)]
ServiceDep = Annotated[GatewayService, Depends(get_service)]


@router.get("/models")
async def list_models(_principal: PrincipalDep, service: ServiceDep) -> ModelList:
    return ModelList(data=[ModelCard(id=model) for model in service.models()])


@router.post("/chat/completions", response_model=ChatCompletion)
async def chat_completions(
    body: ChatCompletionRequest, principal: PrincipalDep, service: ServiceDep
) -> Response:
    """Chat Completions, with `stream: true` sent as server-sent events.

    The `X-PP-Provider` header names the provider that answered: `mock` means demo mode.
    """
    request = body.to_chat_request()
    if not body.stream:
        result = await service.complete(principal, request)
        return Response(
            ChatCompletion.of(result).model_dump_json(),
            media_type="application/json",
            headers={PROVIDER_HEADER: result.provider},
        )

    chunks = await service.stream(principal, request)
    first = await anext(chunks)  # already received, so this never waits on the upstream
    include_usage = body.stream_options is not None and body.stream_options.include_usage
    return StreamingResponse(
        _sse(first, chunks, include_usage=include_usage),
        media_type="text/event-stream",
        headers={PROVIDER_HEADER: first.provider, "Cache-Control": "no-cache"},
    )


async def _sse(
    first: ChatChunk, chunks: AsyncGenerator[ChatChunk], *, include_usage: bool
) -> AsyncIterator[str]:
    # Closing the source right away (rather than at garbage collection) writes the audit
    # log even when the client disconnects mid-stream.
    async with aclosing(chunks):
        async for event in _events(first, chunks, include_usage=include_usage):
            yield event


async def _events(
    first: ChatChunk, chunks: AsyncGenerator[ChatChunk], *, include_usage: bool
) -> AsyncIterator[str]:
    completion_id = new_completion_id()
    usage, model = None, first.model
    try:
        chunk: ChatChunk | None = first
        while chunk is not None:
            usage = chunk.usage or usage
            if chunk.content or chunk.finish_reason or chunk is first:
                payload = ChatCompletionChunk.of(completion_id, chunk, first=chunk is first)
                yield f"data: {payload.model_dump_json(exclude_none=True)}\n\n"
            chunk = await anext(chunks, None)
    except UpstreamUnavailableError:
        logger.warning("stream_interrupted")
        body = error_body("api_error", "upstream_interrupted", "the upstream stopped responding")
        yield f"data: {json.dumps(body)}\n\n"
        return
    if include_usage and usage is not None:
        payload = ChatCompletionChunk.usage_only(completion_id, model, usage)
        yield f"data: {payload.model_dump_json(exclude_none=True)}\n\n"
    yield "data: [DONE]\n\n"
