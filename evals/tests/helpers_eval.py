"""A fake gateway for evaluation tests."""

import json
from collections.abc import Callable

import httpx2

from prompt_puzzle_evals.client import GatewayClient

type Answer = Callable[[dict[str, object]], httpx2.Response]


def completion(content: str, *, provider: str = "gemini", model: str = "m") -> httpx2.Response:
    return httpx2.Response(
        200,
        headers={"x-pp-provider": provider},
        json={
            "id": "x",
            "object": "chat.completion",
            "created": 0,
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
        },
    )


class FakeGateway:
    def __init__(self, answer: Answer) -> None:
        self.answer = answer
        self.requests: list[dict[str, object]] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        return self.answer(body)

    def client(self) -> GatewayClient:
        return GatewayClient(
            "http://gateway.test/v1",
            "pp_test",
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(self)),
        )
