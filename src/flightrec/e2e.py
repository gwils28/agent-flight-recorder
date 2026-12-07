"""End-to-end check of the deployed pipeline: what actually landed in each store?

Sends trajectories with synthetic PII and a known failure rate, then reads Tempo, the vault and
Prometheus back, and compares them with the ground truth kept by the client.
"""

from __future__ import annotations

import json
import math
import random
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor
from opentelemetry.trace import StatusCode

from . import semconv as sc
from .demo import BACKENDS, Backend, MockLLM, support_agent
from .export import setup
from .finops import cost_by_tenant
from .sampling import weighted_rate

PII = ("jane.doe@acme.com", "FR7630006000011234567890189", "4111 1111 1111 1111")


@dataclass
class Truth:
    tenant: str = ""
    spans: int = 0
    failed: bool = False


@dataclass
class TruthRecorder(SpanProcessor):
    traces: dict[str, Truth] = field(default_factory=lambda: defaultdict(Truth))
    chats: list[dict[str, Any]] = field(default_factory=list)

    def on_end(self, span: ReadableSpan) -> None:
        t = self.traces[f"{span.context.trace_id:032x}"]
        attributes = dict(span.attributes or {})
        t.spans += 1
        t.tenant = str(attributes[sc.TENANT])
        t.failed |= span.status.status_code == StatusCode.ERROR
        self.chats.append(attributes)


def _get(url: str, token: str | None = None) -> Any:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def tempo_trace(base: str, trace_id: str) -> dict[str, Any]:
    return _get(f"{base}/api/v2/traces/{trace_id}") or {}


def tempo_spans(base: str, trace_id: str) -> list[dict[str, Any]]:
    """Attributes of each stored span."""
    body = tempo_trace(base, trace_id)
    return [
        {a["key"]: next(iter(a["value"].values()), None) for a in s.get("attributes", [])}
        for rs in body.get("trace", {}).get("resourceSpans", [])
        for ss in rs.get("scopeSpans", [])
        for s in ss.get("spans", [])
    ]


def leaky_client(tenant: str) -> str:
    """A badly instrumented service: raw PII in content, status and exception event."""
    tracer = trace.get_tracer("leaky")
    attributes = {sc.OPERATION: "chat", sc.TENANT: tenant, sc.MODEL: "leaky", sc.FORCE_KEEP: True}
    with tracer.start_as_current_span("chat leaky", attributes=attributes) as span:
        span.set_attribute(sc.INPUT_MESSAGES, json.dumps([{"content": " ".join(PII)}]))
        span.record_exception(ValueError(f"bad user {PII[0]}"))
        span.set_status(StatusCode.ERROR, f"bad user {PII[0]}")
    return f"{span.get_span_context().trace_id:032x}"


def violations(result: dict[str, Any]) -> list[str]:
    """Names of the checks that miss their target."""
    kept, failed = result["failed_kept"].split("/")
    bias = abs(result["weighted_failure_rate"] - result["true_failure_rate"])
    # Three standard errors of the weighted estimator with a 5% baseline (0.4 points at n = 5,000).
    rate, n = result["true_failure_rate"], result["trajectories"]
    tolerance = 3 * rate * math.sqrt(19 / n)
    must_be_zero = (
        "truncated_traces",
        "wrong_tenant_spans",
        "content_keys_in_tempo",
        "pii_in_tempo",
        "pii_in_vault",
        "kept_without_content",
        "leaky_client_pii",
    )
    return [
        *(k for k in must_be_zero if result[k]),
        *(["failed_kept"] if kept != failed else []),
        *(["weighted_failure_rate"] if bias > tolerance else []),
        *(["max_cost_gap_per_tenant"] if result["max_cost_gap_per_tenant"] > 0.01 else []),
    ]


def run(
    trajectories: int,
    vault_token: str,
    error_rate: float = 0.02,
    tenants: int = 20,
    collector: str = "http://localhost:4318",
    tempo: str = "http://localhost:3200",
    vault: str = "http://localhost:4319",
    prometheus: str = "http://localhost:9095",
    wait_s: float = 45,
    seed: int = 0,
) -> dict[str, Any]:
    rnd = random.Random(seed)
    batch = uuid.uuid4().hex[:8]
    recorder = TruthRecorder()
    provider = setup("e2e", collector, queue_size=200_000)
    leaky = leaky_client(f"leaky-{batch}")  # before the recorder: not part of the ground truth
    provider.add_span_processor(recorder)
    crashes = [rnd.random() < error_rate for _ in range(trajectories)]

    def one(i: int) -> None:
        run_id = f"{batch}-{i}"
        BACKENDS[run_id] = Backend(crash=crashes[i])
        support_agent(
            f"I am {PII[0]}, IBAN {PII[1]}, card {PII[2]}: my VPN is down",
            MockLLM(),
            tenant=f"{batch}-t{i % tenants}",
            conversation_id=f"conv-{run_id}",
            run_id=run_id,
        )
        BACKENDS.pop(run_id)

    with ThreadPoolExecutor(32) as pool:
        list(pool.map(one, range(trajectories)))
    provider.force_flush(60_000)
    print(f"sent {trajectories} trajectories, waiting {wait_s:.0f} s for the tail decision")
    time.sleep(wait_s)

    ids = list(recorder.traces)
    with ThreadPoolExecutor(16) as pool:
        stored = dict(zip(ids, pool.map(lambda i: tempo_spans(tempo, i), ids), strict=True))
        kept = {i: spans for i, spans in stored.items() if spans}
        content = dict(
            zip(
                kept,
                pool.map(lambda i: _get(f"{vault}/traces/{i}", vault_token), kept),
                strict=True,
            )
        )
    leaks = [tempo_trace(tempo, leaky), _get(f"{vault}/traces/{leaky}", vault_token)]
    if not all(leaks):
        raise RuntimeError("the leaky trace is missing: the PII check would pass for nothing")
    truth = recorder.traces
    failed = [i for i in ids if truth[i].failed]
    kept_failed = [truth[i].failed for i in kept]
    weights = [float(spans[0].get(sc.SAMPLING_WEIGHT, "nan")) for spans in kept.values()]
    meta_dump, vault_dump = json.dumps(kept), json.dumps(content)

    traced = cost_by_tenant(recorder.chats)
    price_query = " + ".join(
        f'sum by (tenant_id) (gen_ai_tokens_{side}_total{{tenant_id=~"{batch}-.*"}}) * {price}'
        for side, price in (("input", 0.25e-6), ("output", 2.0e-6))
    )
    url = f"{prometheus}/api/v1/query?" + urllib.parse.urlencode({"query": price_query})
    metered = {r["metric"]["tenant_id"]: float(r["value"][1]) for r in _get(url)["data"]["result"]}
    gaps = [abs(metered.get(t, 0.0) - c) / c for t, c in traced.items()]
    return {
        "trajectories": len(ids),
        "stored_fraction": round(len(kept) / len(ids), 4),
        "failed_kept": f"{sum(kept_failed)}/{len(failed)}",
        "truncated_traces": sum(len(s) != truth[i].spans for i, s in kept.items()),
        "wrong_tenant_spans": sum(
            a.get(sc.TENANT) != truth[i].tenant for i, s in kept.items() for a in s
        ),
        "content_keys_in_tempo": sum(
            k in a for s in kept.values() for a in s for k in sc.CONTENT_KEYS
        ),
        "pii_in_tempo": sum(p in meta_dump for p in PII),
        "pii_in_vault": sum(p in vault_dump for p in PII),
        "leaky_client_pii": sum(p in json.dumps(leaks) for p in PII),
        "kept_without_content": sum(not c for c in content.values()),
        "true_failure_rate": round(len(failed) / len(ids), 4),
        "naive_failure_rate": round(sum(kept_failed) / len(kept), 4),
        "weighted_failure_rate": round(weighted_rate(kept_failed, weights), 4),
        "max_cost_gap_per_tenant": round(max(gaps), 5),
    }
