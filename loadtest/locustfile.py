"""50 players at once, plus a client that measures the gateway's own latency.

Started by loadtest/run.sh against local containers, never against production. The run fails
when an SLO from docs/requirements.md is missed.
"""

import os
import random

from locust import FastHttpUser, between, constant, events, task
from locust.env import Environment

API = "http://127.0.0.1:18000"
SUBMIT = "submit"
GATEWAY = "gateway (no upstream)"
PUZZLES = ("uppercase", "reverse-words", "postal-code", "json-profile")

MAX_FAILURE_RATIO = 0.005
MAX_SUBMIT_P95_MS = 8_000
MAX_GATEWAY_P95_MS = 100


class PlayerUser(FastHttpUser):
    """Reads, thinks and submits. Stays under the 10 submissions a minute each player has."""

    host = API
    wait_time = between(3, 7)

    def on_start(self) -> None:
        name = f"load-{random.randrange(10**9)}"
        self.client.post("/game/session", json={"nickname": name, "accept_terms": True})

    @task(3)
    def browse(self) -> None:
        self.client.get("/game/puzzles?lang=en", name="list")
        slug = random.choice(PUZZLES)
        self.client.get(f"/game/puzzles/{slug}?lang=en", name="puzzle")
        self.client.get(f"/game/puzzles/{slug}/ranking", name="ranking")

    @task(2)
    def count_tokens(self) -> None:
        self.client.post("/game/tokens", json={"prompt": "Uppercase this:"}, name="tokens")

    @task(3)
    def submit(self) -> None:
        prompt = random.choice(("Uppercase:", "Upper:", "Copy it:"))
        path = "/game/puzzles/uppercase/submissions"
        with self.client.post(
            path, json={"prompt": prompt}, name=SUBMIT, catch_response=True
        ) as response:
            if response.status_code != 200:
                response.failure(f"HTTP {response.status_code}")
            elif response.json()["status"] == "demo":
                response.failure("demo mode")


class GatewayUser(FastHttpUser):
    """The mock model answers at once, so the response time is the gateway's own."""

    host = API
    fixed_count = 2
    wait_time = constant(1)

    @task
    def complete(self) -> None:
        self.client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {os.environ['LOAD_API_KEY']}"},
            json={"model": "mock", "messages": [{"role": "user", "content": "hi"}]},
            name=GATEWAY,
        )


@events.quitting.add_listener  # type: ignore[untyped-decorator]
def check_slos(environment: Environment, **_kwargs: object) -> None:
    stats = environment.stats
    submit = stats.get(SUBMIT, "POST").get_response_time_percentile(0.95) or 0
    gateway = stats.get(GATEWAY, "POST").get_response_time_percentile(0.95) or 0
    checks = {
        f"failures {stats.total.fail_ratio:.2%}": stats.total.fail_ratio <= MAX_FAILURE_RATIO,
        f"submit p95 {submit:.0f} ms": 0 < submit <= MAX_SUBMIT_P95_MS,
        f"gateway p95 {gateway:.0f} ms": 0 < gateway <= MAX_GATEWAY_P95_MS,
    }
    for text, passed in checks.items():
        print(f"SLO {'ok  ' if passed else 'MISS'} {text}")  # noqa: T201 - the run's report
    environment.process_exit_code = 0 if all(checks.values()) else 1
