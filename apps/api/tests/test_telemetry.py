"""What leaves the process as telemetry, seen by the exporter that would send it."""

import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

from prompt_puzzle.config import Settings
from prompt_puzzle.main import create_app
from prompt_puzzle.telemetry import ALLOWED_ATTRIBUTES, REQUEST_ID_ATTRIBUTE


class KeepingExporter(InMemorySpanExporter):
    """Shutting down must flush, so remember what had arrived by then."""

    def __init__(self) -> None:
        super().__init__()
        self.sent: tuple[ReadableSpan, ...] = ()

    def shutdown(self) -> None:
        self.sent = self.get_finished_spans()
        super().shutdown()


@pytest.fixture
def traced(settings: Settings) -> Settings:
    return settings.model_copy(update={"trace_sample_ratio": 1.0})


def test_spans_carry_only_allowed_attributes(traced: Settings) -> None:
    exporter = KeepingExporter()
    app = create_app(traced, span_exporter=exporter)
    # There is no database here, so the request fails; its span is what matters.
    with TestClient(app, raise_server_exceptions=False) as client:
        client.get(
            "/game/puzzles/some-slug/ranking?q=user-text",
            headers={"X-Request-ID": "req-1", "User-Agent": "secret-agent"},
        )

    (span,) = exporter.sent
    assert span.attributes is not None
    assert set(span.attributes) <= ALLOWED_ATTRIBUTES
    assert span.attributes["http.route"] == "/game/puzzles/{slug}/ranking"
    assert span.attributes[REQUEST_ID_ATTRIBUTE] == "req-1"
    text = span.to_json()
    assert "user-text" not in text
    assert "secret-agent" not in text
    assert "some-slug" not in text


def test_exception_messages_are_not_exported(traced: Settings) -> None:
    exporter = KeepingExporter()
    app = create_app(traced, span_exporter=exporter)

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("the player's prompt")

    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.get("/boom").status_code == 500

    (span,) = exporter.sent
    assert span.status.status_code is StatusCode.ERROR
    assert "the player's prompt" not in span.to_json()


def test_health_checks_are_not_traced(traced: Settings) -> None:
    exporter = KeepingExporter()
    with TestClient(create_app(traced, span_exporter=exporter)) as client:
        client.get("/healthz")
        client.get("/readyz")

    assert exporter.sent == ()


def test_sampling_drops_traces(settings: Settings) -> None:
    exporter = KeepingExporter()
    none = settings.model_copy(update={"trace_sample_ratio": 0.0})
    with TestClient(create_app(none, span_exporter=exporter)) as client:
        client.get("/v1/models")

    assert exporter.sent == ()


def test_blank_connection_string_means_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PP_APPLICATIONINSIGHTS_CONNECTION_STRING", " ")
    monkeypatch.setenv("PP_DATABASE_URL", "postgresql://u:p@127.0.0.1:1/none")

    assert Settings().applicationinsights_connection_string is None
