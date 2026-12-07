"""Tracer provider setup: asynchronous OTLP export, bounded queue, fail-open."""

from __future__ import annotations

import os

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

DEFAULT_ENDPOINT = "http://localhost:4318"


def setup(service: str, endpoint: str | None = None, queue_size: int = 16_384) -> TracerProvider:
    """Export to the Collector, never to a backend. A full queue drops spans, not requests.

    Drops are counted by the SDK's own metrics (``otel.sdk.processor.span.processed`` with an
    ``error.type``), which are off by default: turn them on, then alert on them.
    """
    os.environ.setdefault("OTEL_PYTHON_SDK_INTERNAL_METRICS_ENABLED", "true")
    base = (endpoint or os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", DEFAULT_ENDPOINT)).rstrip("/")
    resource = Resource.create({"service.name": service})
    meter_provider = MeterProvider(
        [PeriodicExportingMetricReader(OTLPMetricExporter(f"{base}/v1/metrics"), 10_000)],
        resource=resource,
    )
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(
        BatchSpanProcessor(
            OTLPSpanExporter(f"{base}/v1/traces"),
            max_queue_size=queue_size,
            max_export_batch_size=1024,
            schedule_delay_millis=500,
            meter_provider=meter_provider,
        )
    )
    trace.set_tracer_provider(provider)
    return provider
