"""Lab: a traced agent loop with SIX production bugs (A to F).

The module runs. Its telemetry lies. Make `make lab` pass without changing public signatures.

A. parallel tool spans are orphans        D. cost is counted twice
B. tenant.id leaks between requests       E. retries are invisible
C. content (PII) is captured by default   F. the deadline never reaches the tools
"""

from __future__ import annotations

import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from opentelemetry import trace
from opentelemetry.trace import SpanKind, Status, StatusCode

JSON = dict[str, Any]
tracer = trace.get_tracer("lab.traced_agent")
PRICE_IN, PRICE_OUT = 0.25e-6, 2.0e-6  # USD per token
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")

_CURRENT_TENANT: str | None = None  # process-wide state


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
        span.set_attribute("tenant.id", _CURRENT_TENANT or "unknown")
        time.sleep(TOOL_LATENCY_S.get(name, 0.05))  # BUG F: the deadline is never read
        return {"tool": name, "ok": True}


def call_llm(llm: MockLLM, messages: list[JSON], max_attempts: int = 3) -> JSON:
    """One inference under a ``chat`` span, with retries."""
    with tracer.start_as_current_span(f"chat {llm.model}", kind=SpanKind.CLIENT) as span:
        span.set_attribute("gen_ai.operation.name", "chat")
        span.set_attribute("gen_ai.provider.name", "mock")
        span.set_attribute("gen_ai.request.model", llm.model)
        span.set_attribute("tenant.id", _CURRENT_TENANT or "unknown")
        span.set_attribute("gen_ai.input.messages", json.dumps(messages))  # BUG C
        for _ in range(max_attempts):
            try:
                msg, n_in, n_out = llm.chat(messages)
                break
            except TransientError:
                continue  # BUG E: swallowed failure, the span ends OK
        else:
            raise TransientError("retries exhausted")
        span.set_attribute("gen_ai.usage.input_tokens", n_in)
        span.set_attribute("gen_ai.usage.output_tokens", n_out)
        return {"message": msg, "input_tokens": n_in, "output_tokens": n_out}


def invoke_agent(tenant: str, user_msg: str, llm: MockLLM, deadline_s: float = 5.0) -> JSON:
    """Root of the trajectory: ``invoke_agent`` span."""
    global _CURRENT_TENANT
    _CURRENT_TENANT = tenant  # BUG B: shared by concurrent requests
    deadline = time.monotonic() + deadline_s
    with tracer.start_as_current_span("invoke_agent support-agent", kind=SpanKind.INTERNAL) as root:
        root.set_attribute("gen_ai.operation.name", "invoke_agent")
        root.set_attribute("gen_ai.agent.name", "support-agent")
        root.set_attribute("tenant.id", tenant)
        messages: list[JSON] = [{"role": "user", "content": user_msg}]
        tot_in = tot_out = 0
        for _turn in range(4):
            r = call_llm(llm, messages)
            tot_in, tot_out = tot_in + r["input_tokens"], tot_out + r["output_tokens"]
            msg = r["message"]
            messages.append(msg)
            if not msg.get("tool_calls"):
                break
            with ThreadPoolExecutor(max_workers=4) as pool:  # BUG A: context stays behind
                futs = [
                    pool.submit(run_tool, c["name"], c["args"], deadline) for c in msg["tool_calls"]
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
    for s in spans:  # BUG D: sums EVERY span that carries gen_ai.usage.*
        a = s.attributes or {}
        total += a.get("gen_ai.usage.input_tokens", 0) * PRICE_IN
        total += a.get("gen_ai.usage.output_tokens", 0) * PRICE_OUT
    return total
