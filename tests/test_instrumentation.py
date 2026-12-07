from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import pytest
from opentelemetry import trace
from opentelemetry.trace import StatusCode

from flightrec import semconv as sc
from flightrec.demo import BACKENDS, Backend, MockLLM, support_agent
from flightrec.finops import cost_by_tenant
from flightrec.instrumentation import (
    LoopDetected,
    TransientError,
    agent,
    inject,
    run_parallel,
    tool,
)


def by_op(spans, op):
    return [s for s in spans.get_finished_spans() if s.attributes[sc.OPERATION] == op]


@pytest.fixture
def backend():
    BACKENDS["r"] = Backend()
    yield BACKENDS["r"]
    BACKENDS.clear()


def test_one_trajectory_is_one_trace(spans):
    support_agent("VPN down", MockLLM(), tenant="acme")
    (root,) = by_op(spans, "invoke_agent")
    tools = by_op(spans, "execute_tool")
    assert len(tools) == 3
    assert all(s.parent.span_id == root.context.span_id for s in tools)
    assert {s.context.trace_id for s in spans.get_finished_spans()} == {root.context.trace_id}


def test_tenant_is_isolated_under_concurrency(spans):
    def one(i):
        t = f"t{i % 7}"
        support_agent("VPN", MockLLM(latency_s=0.001), tenant=t, conversation_id=t)

    with ThreadPoolExecutor(16) as pool:
        list(pool.map(one, range(200)))
    finished = spans.get_finished_spans()
    assert len(finished) == 200 * 6
    assert all(s.attributes[sc.TENANT] == s.attributes[sc.CONVERSATION_ID] for s in finished)


def test_content_is_opt_in_and_masked(spans, monkeypatch):
    msg = "jane.doe@acme.com FR7630006000011234567890189 4111 1111 1111 1111"
    support_agent(msg, MockLLM(), tenant="acme")
    assert not any(k in s.attributes for s in spans.get_finished_spans() for k in sc.CONTENT_KEYS)
    monkeypatch.setenv(sc.CAPTURE_ENV, "SPAN_ONLY")
    support_agent(msg, MockLLM(), tenant="acme")
    dump = " ".join(s.to_json() for s in spans.get_finished_spans())
    assert "[EMAIL] [IBAN] [CARD]" in dump
    assert not any(secret in dump for secret in msg.split())


def test_exception_messages_never_reach_spans(spans, backend):
    backend.crash = True  # its message contains an e-mail address
    assert support_agent("VPN", MockLLM(), tenant="acme", run_id="r").startswith("escalate")
    failed = [s for s in by_op(spans, "execute_tool") if s.status.status_code == StatusCode.ERROR]
    assert [s.attributes[sc.ERROR_TYPE] for s in failed] == ["ConnectionError"]
    assert "jane.doe" not in " ".join(s.to_json() for s in spans.get_finished_spans())


def test_cost_counts_inference_once(spans):
    support_agent("VPN", MockLLM(), tenant="acme")
    (root,) = by_op(spans, "invoke_agent")
    expected = root.attributes[sc.INPUT_TOKENS] * 0.25e-6 + root.attributes[sc.OUTPUT_TOKENS] * 2e-6
    costs = cost_by_tenant(s.attributes for s in spans.get_finished_spans())
    assert costs == {"acme": pytest.approx(expected)}


def test_retries_are_visible_and_bounded(spans):
    support_agent("VPN", MockLLM(fail_first=2), tenant="acme")
    chats = by_op(spans, "chat")
    assert [s.status.status_code == StatusCode.ERROR for s in chats] == [True, True, False, False]
    assert [s.attributes[sc.RETRY_ATTEMPT] for s in chats] == [1, 2, 3, 1]
    spans.clear()
    with pytest.raises(TransientError):
        support_agent("VPN", MockLLM(fail_first=99), tenant="acme")
    assert by_op(spans, "invoke_agent")[0].attributes[sc.DETECTORS] == ("retries_exhausted",)


def test_deadline_cancels_slow_tool_and_flags_trace(spans, backend):
    backend.slow_s = 5
    t0 = time.monotonic()
    with pytest.raises(Exception):  # noqa: B017 - no time left for the second inference
        support_agent("VPN", MockLLM(), tenant="acme", run_id="r", deadline_s=0.2)
    assert time.monotonic() - t0 < 1
    (slow,) = [s for s in by_op(spans, "execute_tool") if s.attributes.get(sc.ERROR_TYPE)]
    assert slow.attributes[sc.ERROR_TYPE] == "timeout"
    (root,) = by_op(spans, "invoke_agent")
    assert root.attributes[sc.FORCE_KEEP] is True
    assert root.attributes[sc.ERROR_TYPE] == "timeout"


def test_tool_loop_is_cut(spans):
    calls = []

    @tool
    def probe(*, x: int) -> int:
        calls.append(x)
        return x

    @agent("looper")
    def looper():
        while True:
            run_parallel([lambda: probe(x=1)])

    with pytest.raises(LoopDetected):
        looper(tenant="acme")
    assert len(calls) == 2  # the third identical call is refused
    assert by_op(spans, "invoke_agent")[0].attributes[sc.DETECTORS] == ("tool_loop",)


def test_hitl_segments_are_linked_traces(spans):
    @agent("approval", risk_tier="r2")
    def segment():
        return trace.get_current_span().get_span_context()

    first = segment(tenant="acme", conversation_id="c1")
    second = segment(tenant="acme", conversation_id="c1", links=[first])
    assert first.trace_id != second.trace_id
    assert by_op(spans, "invoke_agent")[1].links[0].context.trace_id == first.trace_id


CHILD = """
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from flightrec.instrumentation import agent, remote_parent
trace.set_tracer_provider(TracerProvider())

@agent("remote")
def remote():
    return trace.get_current_span()

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        with remote_parent({k.lower(): v for k, v in self.headers.items()}) as tenant:
            s = remote(tenant=tenant)
        ids = [s.context.trace_id, s.parent.span_id, s.attributes["tenant.id"]]
        self.send_response(200); self.end_headers(); self.wfile.write(json.dumps(ids).encode())

server = HTTPServer(("127.0.0.1", 0), H)
print(server.server_port, flush=True)
server.handle_request()
"""


def test_trace_and_tenant_cross_a_process_over_http():
    child = subprocess.Popen([sys.executable, "-c", CHILD], stdout=subprocess.PIPE, text=True)
    try:
        port = int(child.stdout.readline())

        @agent("caller")
        def caller():
            request = urllib.request.Request(f"http://127.0.0.1:{port}/", headers=inject())
            with urllib.request.urlopen(request, timeout=10) as response:
                return trace.get_current_span().get_span_context(), json.load(response)

        here, (trace_id, parent_id, tenant) = caller(tenant="acme")
        assert (trace_id, parent_id, tenant) == (here.trace_id, here.span_id, "acme")
    finally:
        child.kill()
        child.wait()
        child.stdout.close()
