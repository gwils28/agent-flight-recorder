"""Lab: reference solution. Each fix is marked FIX A to FIX F."""

from __future__ import annotations

import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar, copy_context
from dataclasses import dataclass, field
from typing import Any

from opentelemetry import trace
from opentelemetry.trace import SpanKind, Status, StatusCode

JSON = dict[str, Any]
tracer = trace.get_tracer("lab.traced_agent")
PRICE_IN, PRICE_OUT = 0.25e-6, 2.0e-6  # USD per token
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")

INFERENCE = {"chat", "text_completion", "generate_content"}

_TENANT: ContextVar[str] = ContextVar("tenant", default="unknown")  # FIX B


class TransientError(Exception):
    """Provider 429 or 503."""


class ToolTimeout(Exception):
    """The trajectory's deadline passed while a tool was running."""


@dataclass
class MockLLM:
    """Deterministic. Turn 1: three parallel tool calls. Turn 2: final answer.

    ``fail_first``: number of transient failures before the first success (simulates a 429).
    """

    model: str = "mock-1"
    fail_first: int = 0
    _calls: int = field(default=0, init=False)

    def chat(self, messages: list[JSON]) -> tuple[JSON, int, int]:
        self._calls += 1
        if self._calls <= self.fail_first:
            raise TransientError("429 rate limited")
        n_in = sum(len(json.dumps(m)) for m in messages) // 4
        if not any(m["role"] == "tool" for m in messages):
            calls = [
                {"name": n, "args": {"q": messages[-1]["content"][:20]}}
                for n in ("search_kb", "get_account", "get_incidents")
            ]
            return {"role": "assistant", "tool_calls": calls}, n_in, 30
        return {"role": "assistant", "content": "Here is the resolution."}, n_in, 50


TOOL_LATENCY_S: dict[str, float] = {"search_kb": 0.05, "get_account": 0.05, "get_incidents": 0.05}


def run_tool(name: str, args: JSON, deadline: float) -> JSON:
    """Run a tool under an ``execute_tool`` span."""
    with tracer.start_as_current_span(f"execute_tool {name}", kind=SpanKind.INTERNAL) as span:
        span.set_attribute("gen_ai.operation.name", "execute_tool")
        span.set_attribute("gen_ai.tool.name", name)
        span.set_attribute("tenant.id", _TENANT.get())
        latency, left = TOOL_LATENCY_S.get(name, 0.05), deadline - time.monotonic()
        time.sleep(max(0.0, min(latency, left)))  # FIX F: cooperative cancellation
        if latency > left:
            span.set_attribute("error.type", "timeout")
            span.set_status(Status(StatusCode.ERROR))
            return {"tool": name, "ok": False, "error": "timeout"}
        return {"tool": name, "ok": True}


def _capture_content() -> bool:
    """FIX C: opt-in, read at each call."""
    return os.environ.get("OTEL_INSTRUMENTATION_GENAI_CAPTURE_CONTENT") == "SPAN_ONLY"


def call_llm(llm: MockLLM, messages: list[JSON], max_attempts: int = 3) -> JSON:
    """One inference, one ``chat`` span per attempt."""
    for attempt in range(1, max_attempts + 1):  # FIX E
        with tracer.start_as_current_span(f"chat {llm.model}", kind=SpanKind.CLIENT) as span:
            span.set_attribute("gen_ai.operation.name", "chat")
            span.set_attribute("gen_ai.provider.name", "mock")
            span.set_attribute("gen_ai.request.model", llm.model)
            span.set_attribute("tenant.id", _TENANT.get())
            span.set_attribute("retry.attempt", attempt)
            if _capture_content():
                content = EMAIL_RE.sub("[EMAIL]", json.dumps(messages, ensure_ascii=False))
                span.set_attribute("gen_ai.input.messages", content)
            try:
                msg, n_in, n_out = llm.chat(messages)
            except TransientError as exc:
                span.set_attribute("error.type", type(exc).__name__)
                span.set_status(Status(StatusCode.ERROR))
                continue
            span.set_attribute("gen_ai.usage.input_tokens", n_in)
            span.set_attribute("gen_ai.usage.output_tokens", n_out)
            return {"message": msg, "input_tokens": n_in, "output_tokens": n_out}
    raise TransientError("retries exhausted")


def invoke_agent(tenant: str, user_msg: str, llm: MockLLM, deadline_s: float = 5.0) -> JSON:
    """Root of the trajectory: ``invoke_agent`` span."""
    token = _TENANT.set(tenant)
    try:
        return _run(user_msg, llm, deadline_s)
    finally:
        _TENANT.reset(token)


def _run(user_msg: str, llm: MockLLM, deadline_s: float) -> JSON:
    deadline = time.monotonic() + deadline_s
    with tracer.start_as_current_span("invoke_agent support-agent", kind=SpanKind.INTERNAL) as root:
        root.set_attribute("gen_ai.operation.name", "invoke_agent")
        root.set_attribute("gen_ai.agent.name", "support-agent")
        root.set_attribute("tenant.id", _TENANT.get())
        messages: list[JSON] = [{"role": "user", "content": user_msg}]
        tot_in = tot_out = 0
        for _turn in range(4):
            r = call_llm(llm, messages)
            tot_in, tot_out = tot_in + r["input_tokens"], tot_out + r["output_tokens"]
            msg = r["message"]
            messages.append(msg)
            if not msg.get("tool_calls"):
                break
            with ThreadPoolExecutor(max_workers=4) as pool:
                futs = [
                    pool.submit(
                        copy_context().run, run_tool, c["name"], c["args"], deadline
                    )  # FIX A
                    for c in msg["tool_calls"]
                ]
                results = [f.result() for f in futs]
            messages += [{"role": "tool", "content": json.dumps(x)} for x in results]
        root.set_attribute("gen_ai.usage.input_tokens", tot_in)  # legitimate aggregate
        root.set_attribute("gen_ai.usage.output_tokens", tot_out)
        return {
            "answer": messages[-1].get("content"),
            "input_tokens": tot_in,
            "output_tokens": tot_out,
        }


def cost_from_spans(spans: list[Any]) -> float:
    """FinOps cost rebuilt from exported spans."""
    total = 0.0
    for s in spans:
        a = s.attributes or {}
        if a.get("gen_ai.operation.name") not in INFERENCE:  # FIX D
            continue
        total += a.get("gen_ai.usage.input_tokens", 0) * PRICE_IN
        total += a.get("gen_ai.usage.output_tokens", 0) * PRICE_OUT
    return total
