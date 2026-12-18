"""Optional OpenTelemetry export of a task's trace (WP25).

Off unless ``$AGENT_RT_OTEL`` is set (to any non-empty value but ``0``). Then every agent is
instrumented with Pydantic AI's OpenTelemetry instrumentation: each agent run, model request
and tool call becomes a span, exported over OTLP/HTTP to the collector the standard
OpenTelemetry variables name (``$OTEL_EXPORTER_OTLP_ENDPOINT`` or
``$OTEL_EXPORTER_OTLP_TRACES_ENDPOINT``, default ``http://localhost:4318``; headers from
``$OTEL_EXPORTER_OTLP_HEADERS``). The service name is ``agent-runtime`` unless
``$OTEL_SERVICE_NAME`` sets one.

Spans carry model names, token counts and timings, but not prompts, outputs or tool arguments
unless ``$AGENT_RT_OTEL_CONTENT`` is also set: those may hold what a task must not send to a
collector. The tracer provider is this module's own, not the global one, so nothing else in the
process is exported.

The OpenTelemetry SDK and OTLP exporter come with ``pydantic-ai`` (its ``logfire`` extra); no
dependency is added for them.
"""

from __future__ import annotations

import os
from functools import cache

from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter
from pydantic_ai import InstrumentationSettings

__all__ = ["CONTENT_ENV", "ENV", "SERVICE_NAME", "instrumentation", "settings_for"]

ENV = "AGENT_RT_OTEL"
CONTENT_ENV = "AGENT_RT_OTEL_CONTENT"
SERVICE_NAME = "agent-runtime"


def _on(name: str) -> bool:
    return os.environ.get(name, "").strip() not in ("", "0")


def settings_for(
    exporter: SpanExporter, *, content: bool = False, batch: bool = True
) -> InstrumentationSettings:
    """Instrumentation that sends spans to ``exporter`` from a tracer provider of its own, in
    batches (else each span as it ends); ``content`` adds prompts, outputs and tool arguments
    to the spans."""
    provider = TracerProvider(resource=Resource.create({"service.name": SERVICE_NAME}))
    processor = BatchSpanProcessor(exporter) if batch else SimpleSpanProcessor(exporter)
    provider.add_span_processor(processor)
    return InstrumentationSettings(
        tracer_provider=provider,
        include_content=content,
        include_binary_content=False,
    )


@cache
def instrumentation() -> InstrumentationSettings | None:
    """The process's instrumentation, built once: ``None`` unless ``$AGENT_RT_OTEL`` is set."""
    if not _on(ENV):
        return None
    # Imported only when enabled: the exporter reads its endpoint and headers from the
    # standard OpenTelemetry variables.
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    return settings_for(OTLPSpanExporter(), content=_on(CONTENT_ENV))
