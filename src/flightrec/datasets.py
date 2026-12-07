"""Who&When and TRAIL loaders, a synthetic fixture, and conversion to OTLP-ready spans.

Datasets are downloaded at run time. TRAIL is gated and must not be redistributed.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
import time
from collections.abc import Iterable, Mapping
from typing import Any

from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.trace import SpanContext, SpanKind, Status, StatusCode, TraceFlags

from . import semconv as sc
from .localize import Case

WHO_WHEN_REVISION = "59b9fcba1aaed7bbf206b5f4d3c68b8face2f49c"
SUBSETS = ("Hand-Crafted", "Algorithm-Generated")


def step_agent(step: Mapping[str, Any]) -> str:
    """Hand-Crafted has no ``name`` and roles such as ``Orchestrator (-> WebSurfer)``."""
    return str(step.get("name") or re.sub(r"\s*\(.*\)$", "", str(step.get("role") or "?")))


def load_who_and_when(subset: str) -> list[Case]:
    """``mistake_step`` is a 0-based index into ``history`` (checked against the agent names)."""
    import pandas as pd
    from huggingface_hub import hf_hub_download

    path = hf_hub_download(
        "Kevin355/Who_and_When",
        f"{subset}.parquet",
        repo_type="dataset",
        revision=WHO_WHEN_REVISION,
    )
    return [
        Case(
            str(row["question_ID"]),
            str(row["question"]),
            tuple((step_agent(h), str(h.get("content") or "")) for h in row["history"]),
            str(row["mistake_agent"]),
            int(row["mistake_step"]),
        )
        for _, row in pd.read_parquet(path).iterrows()
    ]


def fixture(n: int = 60, seed: int = 0) -> list[Case]:
    """Synthetic failures; 70% carry a visible error ON the faulty step, by construction."""
    rnd = random.Random(seed)
    agents = ["Orchestrator", "WebSurfer", "Coder", "ComputerTerminal"]
    cases = []
    for k in range(n):
        length = rnd.randint(12, 40)
        bad = rnd.randint(2, length - 3)
        steps = [
            (rnd.choice(agents), f"step {i}: " + "lorem ipsum " * rnd.randint(20, 120))
            for i in range(length)
        ]
        if rnd.random() < 0.7:
            agent, text = steps[bad]
            steps[bad] = (agent, f"Error: KeyError 'price' not found. {text}")
        cases.append(Case(f"fx{k}", "Find the cheapest plan.", tuple(steps), steps[bad][0], bad))
    return cases


# --- TRAIL (OpenInference) -----------------------------------------------------------------

OPENINFERENCE_KINDS = {"LLM": "chat", "TOOL": "execute_tool", "AGENT": "invoke_agent"}
OPENINFERENCE_KEYS = {
    "llm.model_name": sc.MODEL,
    "llm.token_count.prompt": sc.INPUT_TOKENS,
    "llm.token_count.completion": sc.OUTPUT_TOKENS,
    "tool.name": sc.TOOL_NAME,
}


def openinference_to_genai(attributes: Mapping[str, Any]) -> dict[str, Any]:
    """Keep only what has a ``gen_ai.*`` meaning; content lands in content attributes."""
    kind = str(attributes.get("openinference.span.kind", "")).upper()
    out: dict[str, Any] = {
        new: attributes[old] for old, new in OPENINFERENCE_KEYS.items() if old in attributes
    }
    if kind in OPENINFERENCE_KINDS:
        out[sc.OPERATION] = OPENINFERENCE_KINDS[kind]
    in_key, out_key = (
        (sc.TOOL_ARGUMENTS, sc.TOOL_RESULT)
        if kind == "TOOL"
        else (sc.INPUT_MESSAGES, sc.OUTPUT_MESSAGES)
    )
    for old, new in (("input.value", in_key), ("output.value", out_key)):
        if old in attributes:
            out[new] = str(attributes[old])
    return out


_DURATION = re.compile(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?")


def iso_duration_ns(text: str) -> int:
    match = _DURATION.fullmatch(text)
    if match is None:
        raise ValueError(f"not an ISO 8601 duration: {text!r}")
    d, h, m, s = (float(g or 0) for g in match.groups())
    return int((((d * 24 + h) * 60 + m) * 60 + s) * 1e9)


def _iso_ns(text: str) -> int:
    import datetime as dt

    parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    return int(parsed.replace(tzinfo=parsed.tzinfo or dt.UTC).timestamp() * 1e6) * 1000


def _flatten(spans: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    out = []
    for s in spans:
        out += [s, *_flatten(s.get("child_spans") or [])]
    return out


def trail_to_spans(
    trace: Mapping[str, Any], tenant: str = "trail", now_ns: int | None = None, salt: str = ""
) -> list[ReadableSpan]:
    """Rebase a TRAIL trace so that it ends now, keeping durations, gaps and span ids.

    Backends reject or hide spans that are months old. ``salt`` gives each replay a new trace id:
    reusing one would hit the tail sampler's decision cache.
    """
    raw = _flatten(trace["spans"])
    times = [(_iso_ns(s["timestamp"]), iso_duration_ns(s["duration"])) for s in raw]
    shift = (now_ns or time.time_ns()) - max(start + d for start, d in times)
    trace_id = int(hashlib.sha256(f"{trace['trace_id']}{salt}".encode()).hexdigest()[:32], 16)

    def ctx(span_id: str) -> SpanContext:
        return SpanContext(trace_id, int(span_id, 16), False, TraceFlags(TraceFlags.SAMPLED))

    spans = []
    for s, (start, duration) in zip(raw, times, strict=True):
        failed = str(s.get("status_code", "")).upper().endswith("ERROR")
        parent = s.get("parent_span_id")
        spans.append(
            ReadableSpan(
                name=s["span_name"],
                context=ctx(s["span_id"]),
                parent=ctx(parent) if parent else None,
                resource=Resource({"service.name": "trail-replay"}),
                attributes={
                    **openinference_to_genai(s.get("span_attributes") or {}),
                    sc.TENANT: tenant,
                },
                kind=SpanKind.INTERNAL,
                status=Status(StatusCode.ERROR if failed else StatusCode.UNSET),
                start_time=start + shift,
                end_time=start + shift + duration,
            )
        )
    return spans


def load_trail(split: str) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """(trace, labels) pairs. Needs an accepted licence and HF_TOKEN."""
    import pandas as pd
    from huggingface_hub import HfApi, hf_hub_download

    repo = "PatronusAI/TRAIL"
    files = [
        f
        for f in HfApi().list_repo_files(repo, repo_type="dataset")
        if f.endswith(".parquet") and split in f
    ]
    if not files:
        raise FileNotFoundError(f"no parquet file for split {split!r}")
    frames = [pd.read_parquet(hf_hub_download(repo, f, repo_type="dataset")) for f in files]
    return [
        (json.loads(row["trace"]), json.loads(row["labels"]))
        for _, row in pd.concat(frames).iterrows()
    ]


def trail_to_case(trace: Mapping[str, Any], labels: Mapping[str, Any]) -> Case | None:
    """One step per span, in start order; the gold step is the earliest annotated span."""
    raw = sorted(_flatten(trace["spans"]), key=lambda s: _iso_ns(s["timestamp"]))
    index = {s["span_id"]: i for i, s in enumerate(raw)}
    gold = [index[e["location"]] for e in labels.get("errors", []) if e["location"] in index]
    if not gold:
        return None
    steps = tuple(
        (
            s["span_name"].replace(":", " "),
            str((s.get("span_attributes") or {}).get("output.value", "")),
        )
        for s in raw
    )
    step = min(gold)
    return Case(str(trace["trace_id"]), "See the first steps.", steps, steps[step][0], step)
