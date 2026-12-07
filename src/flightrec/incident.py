"""Open an incident: read a trace from the vault, localize the fault, publish the hypothesis."""

from __future__ import annotations

import json
import os
import urllib.request
from typing import Any

from .localize import MockJudge, OpenAICompat, localize_trace
from .vault import StoredSpan


def fetch(trace_id: str, vault: str = "http://localhost:4319") -> list[StoredSpan]:
    headers = {"Authorization": f"Bearer {os.environ['VAULT_READER_TOKEN']}"}
    request = urllib.request.Request(f"{vault}/traces/{trace_id}", headers=headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        return [StoredSpan(**s) for s in json.load(response)]


def post_score(trace_id: str, span_id: str, base: str = "http://localhost:3301") -> None:
    """Write the suspect span as a Langfuse score. Never send the model's free-text reason:
    it can quote the content that the metadata path just removed."""
    score = {
        "traceId": trace_id,
        "observationId": span_id,
        "name": "fault_hypothesis",
        "value": "unconfirmed",
        "dataType": "CATEGORICAL",
    }
    headers = {
        "Authorization": f"Basic {os.environ['LANGFUSE_BASIC_AUTH']}",
        "Content-Type": "application/json",
    }
    request = urllib.request.Request(
        f"{base}/api/public/scores", json.dumps(score).encode(), headers
    )
    with urllib.request.urlopen(request, timeout=30):
        pass


def diagnose(trace_id: str, live: bool, publish: bool) -> dict[str, Any]:
    """REGULATED_TENANTS (comma separated) are refused unless LLM_SELF_HOSTED=true."""
    regulated = frozenset(filter(None, os.environ.get("REGULATED_TENANTS", "").split(",")))
    llm = OpenAICompat() if live else MockJudge()
    # The mock runs in this process, so it counts as self-hosted.
    local = not live or os.environ.get("LLM_SELF_HOSTED", "").lower() == "true"
    diagnosis, span = localize_trace(fetch(trace_id), llm, llm if local else None, regulated)
    if publish and span is not None:
        post_score(trace_id, span.span_id)
    return {
        "trace_id": trace_id,
        "suspect_span": span.span_id if span else None,
        "suspect_name": span.name if span else None,
        "reason": diagnosis.reason,
        "status": "unconfirmed: run a counterfactual replay",
        "judge": "live" if live else "mock (measures no model)",
    }
