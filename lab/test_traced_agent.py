"""Lab tests. `make lab` runs them on lab/exercise; CI runs them on lab/solution."""

from __future__ import annotations

import importlib.util
import os
import sys
import threading
import time
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

PATH = Path(__file__).parent / os.environ.get("LAB", "solution") / "traced_agent.py"
_spec = importlib.util.spec_from_file_location("traced_agent", PATH)
ta = importlib.util.module_from_spec(_spec)
sys.modules["traced_agent"] = ta
_spec.loader.exec_module(ta)

EXPORTER = InMemorySpanExporter()


@pytest.fixture(scope="module", autouse=True)
def _provider() -> None:
    if not isinstance(trace.get_tracer_provider(), TracerProvider):
        trace.set_tracer_provider(TracerProvider())
    trace.get_tracer_provider().add_span_processor(SimpleSpanProcessor(EXPORTER))


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    EXPORTER.clear()
    monkeypatch.delenv("OTEL_INSTRUMENTATION_GENAI_CAPTURE_CONTENT", raising=False)
    yield


def _op(s: ReadableSpan) -> str:
    return str(s.attributes.get("gen_ai.operation.name", ""))


def test_a_tool_spans_share_trace_and_parent() -> None:
    ta.invoke_agent("acme", "My VPN is down", ta.MockLLM())
    spans = EXPORTER.get_finished_spans()
    root = next(s for s in spans if _op(s) == "invoke_agent")
    tools = [s for s in spans if _op(s) == "execute_tool"]
    assert len(tools) == 3
    assert {s.context.trace_id for s in spans} == {root.context.trace_id}, "orphan spans"
    assert all(s.parent and s.parent.span_id == root.context.span_id for s in tools)


def test_b_no_tenant_leak_under_concurrency() -> None:
    def run(t: str) -> None:
        ta.invoke_agent(t, f"ticket {t}", ta.MockLLM())

    threads = [threading.Thread(target=run, args=(t,)) for t in ("acme", "globex")]
    for t in threads:
        t.start()
        time.sleep(0.01)
    for t in threads:
        t.join()
    by_trace: dict[int, set[str]] = defaultdict(set)
    for s in EXPORTER.get_finished_spans():
        by_trace[s.context.trace_id].add(s.attributes["tenant.id"])
    assert sorted(map(sorted, by_trace.values())) == [["acme"], ["globex"]], "tenant leak"


def test_c_content_off_by_default_and_masked(monkeypatch: pytest.MonkeyPatch) -> None:
    key, msg = "gen_ai.input.messages", "I am jane.doe@acme.com, my VPN is down"
    ta.invoke_agent("acme", msg, ta.MockLLM())
    assert not any(key in s.attributes for s in EXPORTER.get_finished_spans()), "no opt-in"
    EXPORTER.clear()
    monkeypatch.setenv("OTEL_INSTRUMENTATION_GENAI_CAPTURE_CONTENT", "SPAN_ONLY")
    ta.invoke_agent("acme", msg, ta.MockLLM())
    captured = [s.attributes[key] for s in EXPORTER.get_finished_spans() if key in s.attributes]
    assert captured, "SPAN_ONLY opt-in ignored"
    assert not any("jane.doe@acme.com" in c for c in captured), "PII not masked"


def test_d_cost_not_double_counted() -> None:
    r = ta.invoke_agent("acme", "My VPN is down", ta.MockLLM())
    expected = r["input_tokens"] * ta.PRICE_IN + r["output_tokens"] * ta.PRICE_OUT
    assert ta.cost_from_spans(list(EXPORTER.get_finished_spans())) == pytest.approx(expected)


def test_e_retries_are_visible() -> None:
    ta.invoke_agent("acme", "My VPN is down", ta.MockLLM(fail_first=2))
    chats = [s for s in EXPORTER.get_finished_spans() if _op(s) == "chat"]
    failed = [s for s in chats if s.status.status_code == StatusCode.ERROR]
    assert len(chats) == 4, "one span per attempt: 2 failures + 2 successful turns"
    assert [s.attributes.get("error.type") for s in failed] == ["TransientError"] * 2


def test_f_deadline_reaches_the_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(ta.TOOL_LATENCY_S, "get_incidents", 1.0)
    t0 = time.monotonic()
    ta.invoke_agent("acme", "My VPN is down", ta.MockLLM(), deadline_s=0.2)
    elapsed = time.monotonic() - t0
    (slow,) = [
        s
        for s in EXPORTER.get_finished_spans()
        if s.attributes.get("gen_ai.tool.name") == "get_incidents"
    ]
    assert elapsed < 0.5, f"deadline ignored: {elapsed:.2f}s"
    assert slow.status.status_code == StatusCode.ERROR
    assert slow.attributes.get("error.type") == "timeout"
