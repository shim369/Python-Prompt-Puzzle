import json

import pytest
from fastapi.testclient import TestClient

from prompt_puzzle.config import Settings
from prompt_puzzle.main import create_app


def test_healthz_is_ok_without_a_database(client: TestClient) -> None:
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readyz_is_503_without_a_database(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    # Leaving the block waits for the app, which logs after it has responded.
    with TestClient(create_app(settings)) as client:
        response = client.get("/readyz")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
    output = capsys.readouterr().out
    assert "readiness_check_failed" in output
    assert "dummy-pw" not in output


@pytest.mark.db
def test_readyz_is_ok_with_a_database(database_url: str) -> None:
    with TestClient(create_app(Settings(database_url=database_url))) as client:
        response = client.get("/readyz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_access_log_has_request_id_but_no_query_string(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    # Leaving the block waits for the app, which logs after it has responded.
    with TestClient(create_app(settings)) as client:
        response = client.get("/healthz?q=user-text", headers={"X-Request-ID": "req-1"})

    assert response.headers["X-Request-ID"] == "req-1"
    output = capsys.readouterr().out
    records = [json.loads(line) for line in output.splitlines()]
    access = next(record for record in records if record["event"] == "http_request")
    assert access["request_id"] == "req-1"
    assert access["path"] == "/healthz"
    assert access["status"] == 200
    assert "user-text" not in json.dumps(access)


@pytest.mark.parametrize("bad_id", ["has space", "x" * 65, '{"a":1}'])
def test_unsafe_request_ids_are_replaced(client: TestClient, bad_id: str) -> None:
    response = client.get("/healthz", headers={"X-Request-ID": bad_id})

    assert response.headers["X-Request-ID"] != bad_id
    assert len(response.headers["X-Request-ID"]) == 32
