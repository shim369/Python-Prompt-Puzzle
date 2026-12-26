"""Request traces for Application Insights, limited to an allowlist (docs/adr/0017).

Off unless PP_APPLICATIONINSIGHTS_CONNECTION_STRING is set. Logs are not sent from here: they
go to stdout, already redacted, and Container Apps forwards them.
"""

import logging
from collections.abc import Sequence

from azure.monitor.opentelemetry.exporter import (
    ApplicationInsightsSampler,
    AzureMonitorTraceExporter,
)
from fastapi import FastAPI
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.trace import Status, set_tracer_provider

from prompt_puzzle.config import Settings

REQUEST_ID_ATTRIBUTE = "pp.request_id"

# Everything else is dropped, notably full URLs (query strings), addresses and user agents.
ALLOWED_ATTRIBUTES = frozenset(
    {
        "http.method",
        "http.request.method",
        "http.response.status_code",
        "http.route",
        "http.scheme",
        "http.status_code",
        "url.scheme",
        REQUEST_ID_ATTRIBUTE,
    }
)


class AllowlistExporter(SpanExporter):
    """Passes on copies of spans without free text.

    Instrumentation records exception messages as events and status descriptions, and those
    may quote user input.
    """

    def __init__(self, inner: SpanExporter) -> None:
        self._inner = inner

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        return self._inner.export([_scrub(span) for span in spans])

    def shutdown(self) -> None:
        self._inner.shutdown()

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        return self._inner.force_flush(timeout_millis)


def _scrub(span: ReadableSpan) -> ReadableSpan:
    attributes = span.attributes or {}
    return ReadableSpan(
        name=span.name,
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes={k: v for k, v in attributes.items() if k in ALLOWED_ATTRIBUTES},
        kind=span.kind,
        status=Status(span.status.status_code),
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )


def install_telemetry(
    app: FastAPI, settings: Settings, exporter: SpanExporter | None = None
) -> TracerProvider | None:
    """Trace requests. The caller shuts the returned provider down. `exporter` is for tests."""
    sends_to_azure = exporter is None
    if exporter is None:
        if settings.applicationinsights_connection_string is None:
            return None
        exporter = AzureMonitorTraceExporter(
            connection_string=settings.applicationinsights_connection_string.get_secret_value(),
            # The container has no durable disk to retry from.
            disable_offline_storage=True,
        )
    # The Azure SDK logs every upload at INFO, which would itself be ingested as logs.
    logging.getLogger("azure").setLevel(logging.WARNING)
    provider = TracerProvider(
        sampler=ApplicationInsightsSampler(settings.trace_sample_ratio),
        resource=Resource.create({SERVICE_NAME: "prompt-puzzle-api"}),
    )
    if sends_to_azure:
        # The exporter reads its resource from the global provider and logs an error without one.
        set_tracer_provider(provider)
    provider.add_span_processor(BatchSpanProcessor(AllowlistExporter(exporter)))
    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=provider,
        excluded_urls="/healthz$,/readyz$",
        exclude_spans=["receive", "send"],
    )
    return provider
