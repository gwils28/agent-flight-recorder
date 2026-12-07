"""In-process checks: tenant isolation under concurrency and instrumentation overhead."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult

from . import semconv as sc
from .demo import MockLLM, support_agent
from .instrumentation import agent, tool


class CollectingExporter(SpanExporter):
    def __init__(self) -> None:
        self.rows: list[tuple[int, str, str]] = []  # (trace id, tenant, conversation id)

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        for s in spans:
            a = s.attributes or {}
            row = (s.context.trace_id, str(a.get(sc.TENANT)), str(a.get(sc.CONVERSATION_ID)))
            self.rows.append(row)
        return SpanExportResult.SUCCESS


@tool
def noop_tool(*, i: int) -> int:
    return i


@agent("bench")
def _overhead(n: int) -> list[float]:
    out = []
    for i in range(n):
        t0 = time.perf_counter()
        noop_tool(i=i)
        out.append(time.perf_counter() - t0)
    return out


def run(trajectories: int = 10_000, tenants: int = 120, workers: int = 32) -> dict[str, Any]:
    exporter = CollectingExporter()
    provider = TracerProvider()
    provider.add_span_processor(
        BatchSpanProcessor(exporter, max_queue_size=200_000, schedule_delay_millis=100)
    )
    trace.set_tracer_provider(provider)
    per_call = _overhead(20_000, tenant="bench")
    provider.force_flush()
    exporter.rows.clear()

    def one(i: int) -> None:
        # The conversation id encodes the expected tenant: an oracle independent of tenant.id.
        tenant = f"t{i % tenants}"
        support_agent("VPN down", MockLLM(), tenant=tenant, conversation_id=f"{tenant}/{i}")

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(one, range(trajectories)))
    provider.force_flush()
    provider.shutdown()
    sizes = Counter(trace_id for trace_id, _, _ in exporter.rows)
    return {
        "trajectories": trajectories,
        "traces": len(sizes),
        "spans": len(exporter.rows),
        "incomplete_traces": sum(n != 6 for n in sizes.values()),
        "wrong_tenant_spans": sum(c.split("/")[0] != t for _, t, c in exporter.rows),
        "overhead_ms_p50": round(float(np.quantile(per_call, 0.5)) * 1000, 4),
        "overhead_ms_p95": round(float(np.quantile(per_call, 0.95)) * 1000, 4),
    }
