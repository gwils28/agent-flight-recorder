"""Estimators for outcome-dependent (tail) sampling."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike


def weighted_rate(events: ArrayLike, weights: ArrayLike) -> float:
    """Horvitz-Thompson ratio estimator (Hajek form): sum(w * e) / sum(w), with w = 1 / pi."""
    e, w = np.asarray(events, float), np.asarray(weights, float)
    return float((w * e).sum() / w.sum())


def weighted_quantile(values: ArrayLike, weights: ArrayLike, q: float) -> float:
    v, w = np.asarray(values, float), np.asarray(weights, float)
    order = np.argsort(v)
    cdf = np.cumsum(w[order]) / w.sum()
    return float(v[order][min(np.searchsorted(cdf, q), len(v) - 1)])


def replays_needed(p: float, confidence: float = 0.95) -> int:
    """Independent replays needed to see a bug of probability ``p`` at least once."""
    if not (0 < p < 1 and 0 < confidence < 1):
        raise ValueError("p and confidence must be in (0, 1)")
    return math.ceil(math.log(1 - confidence) / math.log(1 - p))


@dataclass(frozen=True)
class SamplingStudy:
    true_rate: float
    naive_rate: float
    weighted_rate: float
    true_p95: float
    naive_p95: float
    weighted_p95: float
    stored: float


def simulate(
    n: int = 1_000_000,
    error_rate: float = 0.02,
    baseline: float = 0.05,
    slow_s: float = 20.0,
    seed: int = 0,
) -> SamplingStudy:
    """Keep every failed or slow trace plus ``baseline`` of the rest, then estimate back."""
    rng = np.random.default_rng(seed)
    err = rng.random(n) < error_rate
    lat = np.where(err, rng.lognormal(2.3, 0.6, n), rng.lognormal(1.6, 0.5, n))
    pi = np.where(err | (lat > slow_s), 1.0, baseline)
    kept = rng.random(n) < pi
    w = 1 / pi[kept]
    return SamplingStudy(
        true_rate=float(err.mean()),
        naive_rate=float(err[kept].mean()),
        weighted_rate=weighted_rate(err[kept], w),
        true_p95=float(np.quantile(lat, 0.95)),
        naive_p95=float(np.quantile(lat[kept], 0.95)),
        weighted_p95=weighted_quantile(lat[kept], w, 0.95),
        stored=float(kept.mean()),
    )
