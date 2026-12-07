"""Cost from spans: inference spans only, because ``gen_ai.usage.*`` is not additive."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

from . import semconv as sc

Price = tuple[float, float]  # USD per input token, USD per output token
DEMO_PRICES: dict[str, Price] = {"mock-1": (0.25e-6, 2.0e-6)}


def cost_by_tenant(
    spans: Iterable[Mapping[str, Any]], prices: Mapping[str, Price] = DEMO_PRICES
) -> dict[str, float]:
    """Cost per tenant from span attributes, weighted when the Collector set a sampling weight.

    An unknown model raises KeyError: a silent zero would understate the bill.
    """
    total: dict[str, float] = defaultdict(float)
    for a in spans:
        if a.get(sc.OPERATION) not in sc.INFERENCE_OPERATIONS or sc.INPUT_TOKENS not in a:
            continue
        price_in, price_out = prices[a[sc.MODEL]]
        cost = a[sc.INPUT_TOKENS] * price_in + a.get(sc.OUTPUT_TOKENS, 0) * price_out
        total[a.get(sc.TENANT, "unknown")] += cost * a.get(sc.SAMPLING_WEIGHT, 1.0)
    return dict(total)
