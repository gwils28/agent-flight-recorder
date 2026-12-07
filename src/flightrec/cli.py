"""Command line entry point: ``flightrec <command>``."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any


def _emit(result: dict[str, Any], out: str | None) -> None:
    text = json.dumps(result, indent=2)
    print(text)
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text + "\n", encoding="utf-8")


def _cases(dataset: str) -> list[Any]:
    from . import datasets

    if dataset == "fixture":
        return datasets.fixture()
    if dataset in datasets.SUBSETS:
        return datasets.load_who_and_when(dataset)
    pairs = datasets.load_trail("gaia") + datasets.load_trail("swe_bench")
    return [c for c in (datasets.trail_to_case(t, labels) for t, labels in pairs) if c]


def _replay_demo() -> dict[str, Any]:
    """Record the planted failure in memory, then confirm its cause by counterfactual replay."""
    from cryptography.fernet import Fernet
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from . import semconv as sc
    from .demo import BACKENDS, VPN_OUTAGE, Backend, MockLLM, is_failure, support_agent
    from .replay import Recording, confirm
    from .vault import Vault, parse_otlp

    os.environ[sc.CAPTURE_ENV] = "SPAN_ONLY"
    memory, provider = InMemorySpanExporter(), TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(memory))
    trace.set_tracer_provider(provider)
    BACKENDS["incident"] = Backend(stale_cache=True)
    answer = support_agent("My VPN is down", MockLLM(), tenant="acme", run_id="incident")
    vault = Vault(":memory:", Fernet.generate_key())
    vault.store(parse_otlp(encode_spans(memory.get_finished_spans()).SerializeToString()))
    trace_id = f"{memory.get_finished_spans()[0].context.trace_id:032x}"
    recording = Recording.from_spans(vault.read(trace_id, reader="replay-demo"))

    def run(user_msg: str, llm: Any) -> str:
        return support_agent(user_msg, llm, tenant="replay")

    verdicts = {
        t.name: vars(confirm(run, recording, t.span_id, fix, MockLLM, is_failure))
        for t in recording.tools
        for fix in [VPN_OUTAGE if t.name == "get_incidents" else {"status": "locked"}]
    }
    return {"recorded_answer": answer, "verdict_by_suspect": verdicts}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="flightrec", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name: str, help: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help)
        p.add_argument("--out", help="also write the JSON result to this file")
        return p

    datasets = ["fixture", "Hand-Crafted", "Algorithm-Generated", "trail"]
    p = add("bench", "tenant isolation and instrumentation overhead, in process")
    p.add_argument("--trajectories", type=int, default=10_000)
    add("sampling", "bias of tail sampling, naive and weighted")
    add("replay-demo", "record a failure, confirm its cause by counterfactual replay")
    p = add("rules", "deterministic detectors against annotated failures (no LLM)")
    p.add_argument("--dataset", choices=datasets, default="fixture")
    p = add("localize", "all_at_once against trace_first (mock unless --live)")
    p.add_argument("--dataset", choices=datasets, default="fixture")
    p.add_argument("--live", action="store_true", help="real model: this costs money")
    p.add_argument("--runs", type=int, default=3)
    p.add_argument("--price-in", type=float, default=0.0, help="USD per million input tokens")
    p = add("e2e", "send trajectories through the deployed stack and check every store")
    p.add_argument("--trajectories", type=int, default=5000)
    p.add_argument("--wait", type=float, default=45)
    p = add("incident", "localize the fault of a stored trace (mock unless --live)")
    p.add_argument("trace_id")
    p.add_argument("--live", action="store_true", help="real model: this costs money")
    p.add_argument("--publish", action="store_true", help="write the suspect to Langfuse")
    p = add("trail-replay", "replay TRAIL traces through the Collector (gated dataset)")
    p.add_argument("--split", default="gaia", choices=["gaia", "swe_bench"])
    sub.add_parser("vault", help="run the content vault server")
    a = parser.parse_args(argv)

    if a.command == "vault":
        from .vault import serve

        return serve()
    if a.command == "bench":
        from .bench import run

        result = run(a.trajectories)
    elif a.command == "sampling":
        from .sampling import simulate

        result = {k: round(v, 4) for k, v in vars(simulate()).items()}
    elif a.command == "replay-demo":
        result = _replay_demo()
    elif a.command == "rules":
        from .evals import evaluate_rules

        result = {"dataset": a.dataset, **evaluate_rules(_cases(a.dataset))}
    elif a.command == "localize":
        from .evals import evaluate_localizers
        from .localize import MockJudge, OpenAICompat

        make = (lambda run: OpenAICompat()) if a.live else MockJudge
        model = os.environ["LLM_MODEL"] if a.live else "mock (measures no model)"
        scores = evaluate_localizers(_cases(a.dataset), make, a.runs, a.price_in)
        result = {"dataset": a.dataset, "model": model, **scores}
    elif a.command == "incident":
        from .incident import diagnose

        result = diagnose(a.trace_id, a.live, a.publish)
    elif a.command == "e2e":
        from . import semconv as sc
        from .e2e import run as run_e2e

        os.environ[sc.CAPTURE_ENV] = "SPAN_ONLY"
        result = run_e2e(a.trajectories, os.environ["VAULT_READER_TOKEN"], wait_s=a.wait)
    else:
        import uuid

        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        from .datasets import load_trail, trail_to_spans
        from .export import DEFAULT_ENDPOINT

        exporter = OTLPSpanExporter(f"{DEFAULT_ENDPOINT}/v1/traces")
        salt = uuid.uuid4().hex
        traces = [trail_to_spans(t, salt=salt) for t, _ in load_trail(a.split)]
        statuses = [exporter.export(spans).name for spans in traces]
        result = {"traces": len(traces), "exported": statuses.count("SUCCESS")}
    _emit(result, a.out)
    if a.command == "e2e":
        from .e2e import violations

        if failed := violations(result):
            raise SystemExit(f"E2E FAILED: {', '.join(failed)}")


if __name__ == "__main__":
    main()
