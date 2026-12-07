"""Demo IT support agent: deterministic, offline, zero cost.

The planted failure: ``get_incidents`` reads a stale cache, sees no outage, and the agent
resets the user's password instead of linking the ticket to the VPN incident.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from .instrumentation import JSON, TransientError, agent, chat, run_parallel, sleep, tool

VPN_OUTAGE = {"open": ["INC-42 VPN gateway down"]}
NO_INCIDENT: JSON = {"open": []}


@dataclass
class MockLLM:
    """Turn 1: three parallel tool calls. Turn 2: a decision based on the incident list."""

    fail_first: int = 0
    latency_s: float = 0.0
    model: str = "mock-1"
    provider: str = "mock"
    _calls: int = field(default=0, init=False)

    def chat(self, messages: list[JSON]) -> tuple[JSON, int, int]:
        self._calls += 1
        time.sleep(self.latency_s)
        if self._calls <= self.fail_first:
            raise TransientError("429 rate limited")
        n_in = sum(len(json.dumps(m)) for m in messages) // 4
        results = {m["name"]: m["content"] for m in messages if m["role"] == "tool"}
        if not results:
            query = messages[-1]["content"]
            calls = [
                {"name": "search_kb", "args": {"query": query}},
                {"name": "get_account", "args": {"query": query}},
                {"name": "get_incidents", "args": {"service": "vpn"}},
            ]
            return {"role": "assistant", "tool_calls": calls}, n_in, 30
        incidents = results.get("get_incidents", {})
        if "error" in incidents:
            answer = "escalate: incident list unavailable"
        elif incidents.get("open"):
            answer = f"link_incident: {incidents['open'][0]}"
        else:
            answer = "reset_password"
        return {"role": "assistant", "content": answer}, n_in, 50


@dataclass
class Backend:
    """Fake IT systems. ``stale_cache`` plants the failure, ``slow_s`` triggers the deadline."""

    stale_cache: bool = False
    slow_s: float = 0.0
    crash: bool = False


BACKENDS: dict[str, Backend] = {}


@tool
def search_kb(*, query: str) -> JSON:
    return {"article": "KB-7: check the VPN gateway status first", "query": query}


@tool
def get_account(*, query: str) -> JSON:
    return {"status": "active", "mfa": True}


@tool
def get_incidents(*, service: str) -> JSON:
    from .instrumentation import current_segment

    backend = BACKENDS.get(current_segment().run_id or "", Backend())
    if backend.slow_s:
        sleep(backend.slow_s)
    if backend.crash:
        raise ConnectionError("incident API refused a call for jane.doe@acme.com")
    return NO_INCIDENT if backend.stale_cache else VPN_OUTAGE


TOOLS = {t.__name__: t for t in (search_kb, get_account, get_incidents)}


@agent("support-agent", token_budget=20_000)
def support_agent(user_msg: str, llm: Any, max_turns: int = 4) -> str:
    messages: list[JSON] = [{"role": "user", "content": user_msg}]
    for _ in range(max_turns):
        message = chat(llm, messages)
        messages.append(message)
        calls = message.get("tool_calls")
        if not calls:
            return message["content"]
        results = run_parallel([lambda c=c: TOOLS[c["name"]](**c["args"]) for c in calls])
        messages += [
            {"role": "tool", "name": c["name"], "content": r}
            for c, r in zip(calls, results, strict=True)
        ]
    raise RuntimeError("no answer after max_turns")


def is_failure(answer: str) -> bool:
    """Business oracle of the demo: during a VPN outage, resetting a password is wrong."""
    return answer.startswith("reset_password")
