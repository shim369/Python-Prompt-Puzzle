"""An in-memory stand-in for the admin API, served through httpx.MockTransport."""

import json
from collections.abc import Callable
from typing import Any

import httpx

from prompt_puzzle_admin.client import AdminClient

Handler = Callable[[httpx.Request, Any], httpx.Response]

DEFINITION: dict[str, Any] = {
    "slug": "uppercase",
    "difficulty": 1,
    "sort_order": 10,
    "published": True,
    "input": "the quick brown fox",
    "max_tokens": 64,
    "rule": {"type": "exact", "expected": "THE QUICK BROWN FOX"},
    "reference_answers": ["THE QUICK BROWN FOX"],
    "system_prompt": None,
    "judge_prompt": None,
    "runs": None,
    "texts": {
        "en": {"title": "Shout it", "description": "Capitals.", "output_format": "Upper case."},
        "ja": {"title": "大文字", "description": "大文字に。", "output_format": "大文字。"},
    },
}


def detail(**changes: Any) -> dict[str, Any]:  # noqa: ANN401
    return {
        "definition": DEFINITION | changes,
        "system_version": None,
        "judge_version": None,
        "submissions": 0,
    }


def version(number: int, body: str, *, in_use: bool = False) -> dict[str, Any]:
    return {
        "version": number,
        "body": body,
        "created_by": "ops" if number > 1 else None,
        "created_at": "2026-12-26T01:02:03+00:00",
        "in_use": in_use,
    }


def error(status: int, code: str, message: str) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": code, "message": message}})


class FakeApi:
    def __init__(self) -> None:
        self.routes: dict[tuple[str, str], Handler | httpx.Response | object] = {}
        self.requests: list[httpx.Request] = []

    def on(self, method: str, path: str, answer: Handler | httpx.Response | object) -> None:
        self.routes[(method, path)] = answer

    def bodies(self, method: str, path: str) -> list[Any]:
        return [
            json.loads(r.content) if r.content else None
            for r in self.requests
            if r.method == method and r.url.path == path
        ]

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.routes.get((request.method, request.url.path))
        if answer is None:
            return error(404, "not_found", f"{request.url.path} not found")
        if isinstance(answer, httpx.Response):
            return answer
        if callable(answer):
            body = json.loads(request.content) if request.content else None
            result: httpx.Response = answer(request, body)
            return result
        return httpx.Response(200, json=answer)

    def client(self) -> AdminClient:
        return AdminClient(
            "http://api.test",
            "pp_admin",
            "ops@example.com",
            transport=httpx.MockTransport(self._handle),
        )
