"""Router for the OpenAI-compatible API. Endpoints arrive in phase 2."""

from fastapi import APIRouter

router = APIRouter(prefix="/v1", tags=["gateway"])
