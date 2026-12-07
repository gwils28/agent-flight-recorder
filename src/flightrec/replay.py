"""Deterministic and counterfactual replay from recorded content.

A diagnosis is a hypothesis until it passes three checks:

1. the faithful replay reproduces the recorded failure;
2. with the suspect tool result corrected, the failure disappears;
3. the control arm (same restart point, original result) still fails. Without it, a lucky
   resampling of a non-deterministic model would look like a fix.
"""

from __future__ import annotations

import json
import math
import threading
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from . import semconv as sc
from .instrumentation import JSON, LLM, RecordedToolError, ReplayDivergence, replayer
from .redact import redacted_json
from .vault import StoredSpan


@dataclass(frozen=True)
class ToolCall:
    span_id: str
    name: str
    args_key: str
    result: Any = None
    error: str | None = None


@dataclass(frozen=True)
class Recording:
    user_msg: str
    messages: tuple[JSON, ...]  # assistant messages, in order
    tools: tuple[ToolCall, ...]

    @classmethod
    def from_spans(cls, spans: Iterable[StoredSpan]) -> Recording:
        ordered = sorted(spans, key=lambda s: s.start_ns)
        chats = [s for s in ordered if sc.OUTPUT_MESSAGES in s.attributes]
        if not chats:
            raise ValueError("no recorded inference: was content capture enabled?")
        tools = [s for s in ordered if sc.TOOL_ARGUMENTS in s.attributes]
        return cls(
            user_msg=json.loads(chats[0].attributes[sc.INPUT_MESSAGES])[0]["content"],
            messages=tuple(json.loads(s.attributes[sc.OUTPUT_MESSAGES])[0] for s in chats),
            tools=tuple(
                ToolCall(
                    s.span_id,
                    s.attributes[sc.TOOL_NAME],
                    s.attributes[sc.TOOL_ARGUMENTS],
                    json.loads(s.attributes.get(sc.TOOL_RESULT, "null")),
                    s.attributes.get(sc.ERROR_TYPE),
                )
                for s in tools
            ),
        )


class ReplaySession:
    """Plays the recorded LLM and tools; after ``restart_at``, hands over to ``live_llm``.

    Tools are always stubs, even after the handover.
    """

    model = "replay"
    provider = "flightrec"

    def __init__(
        self,
        recording: Recording,
        restart_at: str | None = None,
        override: Any = None,
        use_override: bool = False,
        live_llm: LLM | None = None,
    ) -> None:
        if restart_at is not None and restart_at not in {t.span_id for t in recording.tools}:
            raise ValueError(f"unknown tool span: {restart_at}")
        if restart_at is not None and live_llm is None:
            raise ValueError("a restart needs a live_llm: recorded messages stop being valid")
        self._messages = list(recording.messages)
        self._queues: dict[tuple[str, str], list[ToolCall]] = defaultdict(list)
        for t in recording.tools:
            self._queues[t.name, t.args_key].append(t)
        self._restart_at = restart_at
        self._override, self._use_override = override, use_override
        self._live_llm = live_llm
        self._diverged = False
        self._lock = threading.Lock()

    def chat(self, messages: list[JSON]) -> tuple[JSON, int, int]:
        if self._diverged and self._live_llm is not None:
            return self._live_llm.chat(messages)
        if not self._messages:
            raise ReplayDivergence("more inferences than recorded")
        return self._messages.pop(0), 0, 0

    def tool_result(self, name: str, args: JSON) -> Any:
        with self._lock:
            queue = self._queues[name, redacted_json(args)]
            if not queue:
                raise ReplayDivergence(f"{name} was never called with these arguments")
            call = queue.pop(0)
            if call.span_id == self._restart_at:
                self._diverged = True
                if self._use_override:
                    return self._override
            if call.error:
                raise RecordedToolError(call.error)
            return call.result


AgentRun = Callable[[str, LLM], Any]  # (user message, llm) -> answer


def replay(run: AgentRun, recording: Recording, session: ReplaySession | None = None) -> Any:
    session = session or ReplaySession(recording)
    token = replayer.set(session)
    try:
        return run(recording.user_msg, session)
    finally:
        replayer.reset(token)


def fisher_one_sided(fail_a: int, fail_b: int, n: int) -> float:
    """P(arm A fails at least this much more than arm B by chance), n runs per arm."""
    total = fail_a + fail_b
    ways = sum(math.comb(n, k) * math.comb(n, total - k) for k in range(fail_a, min(n, total) + 1))
    return ways / math.comb(2 * n, total)


@dataclass(frozen=True)
class Verdict:
    status: str  # confirmed | not_confirmed | not_reproducible
    control_failures: int
    counterfactual_failures: int
    runs: int
    p_value: float


def confirm(
    run: AgentRun,
    recording: Recording,
    suspect_span: str,
    corrected: Any,
    live_llm: Callable[[], LLM],
    is_failure: Callable[[Any], bool],
    runs: int = 5,
    alpha: float = 0.05,
) -> Verdict:
    if not is_failure(replay(run, recording)):
        return Verdict("not_reproducible", 0, 0, 0, 1.0)

    def failures(use_override: bool) -> int:
        sessions = (
            ReplaySession(recording, suspect_span, corrected, use_override, live_llm())
            for _ in range(runs)
        )
        return sum(is_failure(replay(run, recording, s)) for s in sessions)

    control, counterfactual = failures(False), failures(True)
    p = fisher_one_sided(control, counterfactual, runs)
    ok = counterfactual == 0 and p < alpha
    return Verdict(
        "confirmed" if ok else "not_confirmed", control, counterfactual, runs, round(p, 4)
    )
