"""Instrumentation for agent loops: ``@agent``, ``@tool``, ``chat`` and ``run_parallel``.

Guarantees, each covered by a test:

* spans of parallel tools stay in the trajectory's trace;
* ``tenant.id`` lives in a ``ContextVar``, never in process state;
* content is captured only on opt-in, always masked; exception messages are never recorded;
* one ``chat`` span per attempt, so retries are visible;
* the deadline reaches the tools, which cancel cooperatively;
* online detectors flag the root span (``debug.force_keep``) before the tail decision.
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from dataclasses import dataclass, field
from typing import Any, Protocol

from opentelemetry import baggage, context, propagate, trace
from opentelemetry.trace import Link, Span, SpanContext, SpanKind, Status, StatusCode

from . import semconv as sc
from .redact import redacted_json

JSON = dict[str, Any]
tracer = trace.get_tracer("flightrec")


class TransientError(Exception):
    """Provider 429 or 503: worth a retry."""


class DeadlineExceeded(Exception):
    """The trajectory ran out of time."""


class LoopDetected(Exception):
    """The same tool was called with the same arguments too many times."""


class ReplayDivergence(Exception):
    """The replayed agent asked for something that was never recorded."""


class RecordedToolError(Exception):
    """Replays a tool failure; ``error_type`` is the recorded one."""

    def __init__(self, error_type: str) -> None:
        super().__init__(error_type)
        self.error_type = error_type


class LLM(Protocol):
    model: str
    provider: str

    def chat(self, messages: list[JSON]) -> tuple[JSON, int, int]:
        """Return (assistant message, input tokens, output tokens)."""
        ...


class ToolReplayer(Protocol):
    def tool_result(self, name: str, args: JSON) -> Any: ...


@dataclass
class Segment:
    """State of one execution segment, shared by its threads."""

    agent: str
    tenant: str
    deadline: float
    conversation_id: str | None = None
    run_id: str | None = None
    token_budget: int | None = None
    max_repeats: int = 3
    input_tokens: int = 0
    output_tokens: int = 0
    detectors: set[str] = field(default_factory=set)
    _calls: Counter[str] = field(default_factory=Counter)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def add_tokens(self, n_in: int, n_out: int) -> None:
        with self._lock:
            self.input_tokens += n_in
            self.output_tokens += n_out
            used = self.input_tokens + self.output_tokens
            if self.token_budget is not None and used > self.token_budget:
                self.detectors.add("token_budget")

    def flag(self, detector: str) -> None:
        with self._lock:
            self.detectors.add(detector)

    def register_call(self, name: str, args: JSON) -> None:
        """Cut a tool loop. Only a hash of the arguments is kept, never their content."""
        key = hashlib.sha256(f"{name}:{json.dumps(args, sort_keys=True, default=str)}".encode())
        with self._lock:
            self._calls[key.hexdigest()] += 1
            if self._calls[key.hexdigest()] >= self.max_repeats:
                self.detectors.add("tool_loop")
                raise LoopDetected(name)


_segment: ContextVar[Segment | None] = ContextVar("flightrec_segment", default=None)
replayer: ContextVar[ToolReplayer | None] = ContextVar("flightrec_replayer", default=None)


def current_segment() -> Segment:
    segment = _segment.get()
    if segment is None:
        raise RuntimeError("no active agent segment: call this from an @agent function")
    return segment


# --- deadline ------------------------------------------------------------------------------


def remaining() -> float:
    """Seconds left. Pass it as the timeout of every HTTP or database call made by a tool."""
    return current_segment().deadline - time.monotonic()


def check_deadline() -> None:
    if remaining() <= 0:
        raise DeadlineExceeded


def sleep(seconds: float) -> None:
    """Deadline-aware sleep: wakes up and raises when the trajectory's time is over."""
    left = remaining()
    time.sleep(max(0.0, min(seconds, left)))
    if seconds >= left:
        raise DeadlineExceeded


# --- spans ---------------------------------------------------------------------------------


def capture_content() -> bool:
    """Read at each call, so the opt-in can be switched without a restart."""
    return os.environ.get(sc.CAPTURE_ENV, "NO_CONTENT").upper() in {"SPAN_ONLY", "SPAN_AND_EVENT"}


def _error_type(exc: BaseException) -> str:
    if isinstance(exc, RecordedToolError):
        return exc.error_type
    return "timeout" if isinstance(exc, DeadlineExceeded | TimeoutError) else type(exc).__name__


@contextmanager
def _span(
    name: str, kind: SpanKind, attributes: Mapping[str, Any], links: Sequence[Link] = ()
) -> Iterator[Span]:
    segment = current_segment()
    common = {
        sc.TENANT: segment.tenant,
        sc.CONVERSATION_ID: segment.conversation_id,
        sc.RUN_ID: segment.run_id,
    }
    attrs = {k: v for k, v in {**common, **attributes}.items() if v is not None}
    # The SDK would store exception messages and stack traces, which can hold PII.
    with tracer.start_as_current_span(
        name,
        kind=kind,
        attributes=attrs,
        links=links,
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        try:
            yield span
        except BaseException as exc:
            span.set_attribute(sc.ERROR_TYPE, _error_type(exc))
            span.set_status(Status(StatusCode.ERROR))
            raise


def agent(
    name: str,
    *,
    risk_tier: str | None = None,
    token_budget: int | None = None,
    max_repeats: int = 3,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Run a function as one execution segment under an ``invoke_agent`` span.

    The decorated function takes extra keyword arguments: ``tenant`` (required), ``deadline_s``,
    ``conversation_id``, ``run_id`` and ``links``. After a human interruption, start a new
    segment with ``links=[previous_span_context]``: never keep a span open while waiting.
    """

    def decorate(fn: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(fn)
        def wrapper(
            *args: Any,
            tenant: str,
            deadline_s: float = 30.0,
            conversation_id: str | None = None,
            run_id: str | None = None,
            links: Sequence[SpanContext] = (),
            **kwargs: Any,
        ) -> Any:
            segment = Segment(
                agent=name,
                tenant=tenant,
                deadline=time.monotonic() + deadline_s,
                conversation_id=conversation_id,
                run_id=run_id,
                token_budget=token_budget,
                max_repeats=max_repeats,
            )
            token = _segment.set(segment)
            attrs = {
                sc.OPERATION: "invoke_agent",
                sc.AGENT_NAME: name,
                sc.RISK_TIER: risk_tier,
            }
            try:
                with _span(
                    f"invoke_agent {name}", SpanKind.INTERNAL, attrs, [Link(c) for c in links]
                ) as root:
                    try:
                        return fn(*args, **kwargs)
                    finally:
                        # Display aggregate: cost is computed on inference spans only.
                        root.set_attribute(sc.INPUT_TOKENS, segment.input_tokens)
                        root.set_attribute(sc.OUTPUT_TOKENS, segment.output_tokens)
                        if segment.detectors:
                            root.set_attribute(sc.FORCE_KEEP, True)
                            root.set_attribute(sc.DETECTORS, sorted(segment.detectors))
            finally:
                _segment.reset(token)

        return wrapper

    return decorate


def tool(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Run a keyword-only tool under an ``execute_tool`` span.

    During a replay the real function is never called: side effects cannot happen twice.
    """
    name = fn.__name__

    @functools.wraps(fn)
    def wrapper(**kwargs: Any) -> Any:
        segment = current_segment()
        attrs = {sc.OPERATION: "execute_tool", sc.TOOL_NAME: name}
        with _span(f"execute_tool {name}", SpanKind.INTERNAL, attrs) as span:
            if capture_content():
                span.set_attribute(sc.TOOL_ARGUMENTS, redacted_json(kwargs))
            try:
                segment.register_call(name, kwargs)
                check_deadline()
                stub = replayer.get()
                result = stub.tool_result(name, kwargs) if stub else fn(**kwargs)
            except DeadlineExceeded:
                segment.flag("deadline")
                raise
            if capture_content():
                span.set_attribute(sc.TOOL_RESULT, redacted_json(result))
            return result

    return wrapper


def chat(llm: LLM, messages: list[JSON], max_attempts: int = 3, backoff_s: float = 0.05) -> JSON:
    """One inference, one ``chat`` span per attempt, backoff bounded by the deadline."""
    segment = current_segment()
    attrs = {sc.OPERATION: "chat", sc.PROVIDER: llm.provider, sc.MODEL: llm.model}
    for attempt in range(1, max_attempts + 1):
        try:
            with _span(
                f"chat {llm.model}", SpanKind.CLIENT, {**attrs, sc.RETRY_ATTEMPT: attempt}
            ) as span:
                check_deadline()
                if capture_content():
                    span.set_attribute(sc.INPUT_MESSAGES, redacted_json(messages))
                message, n_in, n_out = llm.chat(messages)
                span.set_attribute(sc.INPUT_TOKENS, n_in)
                span.set_attribute(sc.OUTPUT_TOKENS, n_out)
                segment.add_tokens(n_in, n_out)
                if capture_content():
                    span.set_attribute(sc.OUTPUT_MESSAGES, redacted_json([message]))
                return message
        except TransientError:
            if attempt == max_attempts:
                segment.flag("retries_exhausted")
                raise
            sleep(backoff_s * 2 ** (attempt - 1))
    raise AssertionError("unreachable")


def run_parallel(calls: Sequence[Callable[[], Any]], max_workers: int = 8) -> list[Any]:
    """Run tool calls in threads that inherit the OTel context, the tenant and the deadline.

    A failed call yields ``{"error": <type>}`` so that the agent can react to it. A tool must
    cooperate (``remaining``, ``sleep``): Python cannot kill a thread that ignores its deadline.
    """

    def guarded(call: Callable[[], Any]) -> Any:
        try:
            return call()
        except (LoopDetected, ReplayDivergence):
            raise
        except Exception as exc:
            return {"error": _error_type(exc)}

    if not calls:
        return []
    with ThreadPoolExecutor(max_workers=min(max_workers, len(calls))) as pool:
        # One context copy per call: a Context cannot be entered by two threads at once.
        futures = [pool.submit(copy_context().run, guarded, call) for call in calls]
        return [f.result() for f in futures]


# --- process boundaries --------------------------------------------------------------------


def inject(carrier: dict[str, str] | None = None) -> dict[str, str]:
    """Trace context and tenant for an INTERNAL peer: HTTP headers or the ``_meta`` of an MCP call.

    The tenant travels as W3C baggage. Do not send this carrier to a third party.
    """
    carrier = {} if carrier is None else carrier
    propagate.inject(carrier, context=baggage.set_baggage(sc.TENANT, current_segment().tenant))
    return carrier


@contextmanager
def remote_parent(carrier: Mapping[str, str]) -> Iterator[str | None]:
    """Continue a trace received from an authenticated internal peer; yields its tenant."""
    ctx = propagate.extract(carrier)
    token = context.attach(ctx)
    try:
        tenant = baggage.get_baggage(sc.TENANT, ctx)
        yield str(tenant) if tenant is not None else None
    finally:
        context.detach(token)
