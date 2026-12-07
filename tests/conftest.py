from __future__ import annotations

from collections.abc import Iterator

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from flightrec import semconv as sc

EXPORTER = InMemorySpanExporter()


@pytest.fixture(autouse=True)
def spans(monkeypatch: pytest.MonkeyPatch) -> Iterator[InMemorySpanExporter]:
    """Attach the shared exporter to the process provider, whoever created it."""
    provider = trace.get_tracer_provider()
    if not isinstance(provider, TracerProvider):
        provider = TracerProvider()
        trace.set_tracer_provider(provider)
    if not getattr(provider, "_flightrec_test", False):
        provider.add_span_processor(SimpleSpanProcessor(EXPORTER))
        provider._flightrec_test = True
    EXPORTER.clear()
    monkeypatch.delenv(sc.CAPTURE_ENV, raising=False)
    yield EXPORTER
