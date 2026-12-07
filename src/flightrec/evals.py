"""Evaluation of rules and localizers, with intervals that respect the sample size."""

from __future__ import annotations

import math
import statistics
import time
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np

from .localize import METHODS, Case, Completer, first_suspect


def wilson(successes: float, n: int, z: float = 1.96) -> tuple[float, float]:
    p = successes / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return round(centre - half, 3), round(centre + half, 3)


def evaluate_rules(cases: Sequence[Case]) -> dict[str, Any]:
    """How far do deterministic rules go alone? Zero LLM call."""
    n = len(cases)
    t0 = time.perf_counter()
    suspects = [first_suspect(c) for c in cases]
    ms = (time.perf_counter() - t0) * 1000 / n
    gaps = [f - c.gold_step for c, f in zip(cases, suspects, strict=True) if f is not None]
    exact = sum(g == 0 for g in gaps)
    after = [g for g in gaps if g >= 0]
    return {
        "n": n,
        "mean_steps": round(statistics.mean(len(c.steps) for c in cases), 1),
        "coverage": round(len(gaps) / n, 3),
        "symptom_is_cause": round(exact / n, 3),
        "symptom_is_cause_ci95": wilson(exact, n),
        "symptom_within_1": round(sum(abs(g) <= 1 for g in gaps) / n, 3),
        "cause_in_window_3": round(sum(abs(g) <= 3 for g in gaps) / n, 3),
        # Best possible trace_first score: cause inside the window, or no suspect (full read).
        "step_ceiling_by_window": {
            str(w): round((n - len(gaps) + sum(abs(g) <= w for g in gaps)) / n, 3)
            for w in (1, 3, 5, 10)
        },
        "symptom_before_cause": round(sum(g < 0 for g in gaps) / n, 3),
        "median_lag_steps": statistics.median(after) if after else None,
        "ms_per_trajectory": round(ms, 3),
    }


def evaluate_localizers(
    cases: Sequence[Case],
    make_llm: Callable[[int], Completer],
    runs: int = 3,
    price_in: float = 0.0,
    seed: int = 0,
) -> dict[str, Any]:
    """``price_in`` in USD per million input tokens."""
    hits: dict[str, np.ndarray] = {}
    out: dict[str, Any] = {"n": len(cases), "runs": runs, "methods": {}}
    for name, method in METHODS.items():
        results = [[method(llm, c) for c in cases] for llm in map(make_llm, range(runs))]
        flat = [d for run in results for d in run]

        def rate(ok: Callable[[Any, Case], bool], results: Any = results) -> np.ndarray:
            return np.array(
                [[float(ok(d, c)) for d, c in zip(r, cases, strict=True)] for r in results]
            )

        step = rate(lambda d, c: d.step == c.gold_step)
        agent = rate(lambda d, c: d.agent == c.gold_agent)
        near = rate(lambda d, c: d.step is not None and abs(d.step - c.gold_step) <= 1)
        hits[name] = step.mean(axis=0)
        tokens = statistics.mean(d.input_tokens for d in flat)
        out["methods"][name] = {
            "agent": round(float(agent.mean()), 3),
            "step": round(float(step.mean()), 3),
            "step_sd_between_runs": round(float(step.mean(axis=1).std(ddof=runs > 1)), 3),
            "step_ci95": wilson(float(hits[name].sum()), len(cases)),
            "step_within_1": round(float(near.mean()), 3),
            "input_tokens": round(tokens),
            "usd_per_1000": round(tokens * price_in / 1000, 2),
            "p50_s": round(float(np.quantile([d.latency_s for d in flat], 0.5)), 2),
            "p95_s": round(float(np.quantile([d.latency_s for d in flat], 0.95)), 2),
            "invalid": round(sum(d.step is None for d in flat) / len(flat), 3),
        }
    # Paired bootstrap over cases: runs of one case are not independent observations.
    diff = hits["trace_first"] - hits["all_at_once"]
    rng = np.random.default_rng(seed)
    boot = diff[rng.integers(0, len(diff), (10_000, len(diff)))].mean(axis=1)
    lo, hi = (round(float(q), 3) for q in np.quantile(boot, [0.025, 0.975]))
    m = out["methods"]
    out["step_gain"] = round(float(diff.mean()), 3)
    out["step_gain_ci95"] = [lo, hi]
    out["non_inferior_5pts"] = lo > -0.05
    out["token_ratio"] = round(
        m["trace_first"]["input_tokens"] / max(1, m["all_at_once"]["input_tokens"]), 3
    )
    return out
