"""Helpers for the course pages: capture spans, draw figures, print result tables."""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import numpy as np
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from . import semconv as sc
from .i18n import number, percent, t
from .sampling import SamplingStudy, replays_needed

RESULTS = Path(__file__).resolve().parents[2] / "results"
BLUE, ORANGE = "#2a78d6", "#eb6834"
INK, MUTED, GRID = "#191919", "#666666", "#e7e7e7"
_memory = InMemorySpanExporter()


@contextmanager
def capture() -> Iterator[list[ReadableSpan]]:
    """Collect the spans finished inside the block, in start order."""
    if not isinstance(trace.get_tracer_provider(), TracerProvider):
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(_memory))
        trace.set_tracer_provider(provider)
    _memory.clear()
    spans: list[ReadableSpan] = []
    yield spans
    spans += sorted(_memory.get_finished_spans(), key=lambda s: s.start_time)


def print_tree(spans: Sequence[ReadableSpan], *keys: str) -> None:
    """Indented span tree with the chosen attributes."""

    def walk(parent: int | None, depth: int) -> None:
        for s in spans:
            if (s.parent.span_id if s.parent else None) == parent:
                a = s.attributes or {}
                shown = "  ".join(
                    f"{k.removeprefix('gen_ai.').removeprefix('usage.')}={a[k]}"
                    for k in keys
                    if k in a
                )
                print(f"{'   ' * depth}{s.name:<{32 - 3 * depth}}{shown}")
                walk(s.context.span_id, depth + 1)

    walk(None, 0)


def result(name: str) -> dict[str, Any]:
    return json.loads((RESULTS / f"{name}.json").read_text(encoding="utf-8"))


def _axes(width: float = 8, height: float = 3.2, ncols: int = 1) -> tuple[Any, Any]:
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(ncols=ncols, figsize=(width, height), layout="constrained")
    for ax in np.atleast_1d(axes):
        ax.spines[["top", "right", "left"]].set_visible(False)
        ax.spines["bottom"].set_color(GRID)
        ax.tick_params(colors=MUTED, length=0)
        ax.set_axisbelow(True)
    return fig, axes


def waterfall(spans: Sequence[ReadableSpan]) -> None:
    from matplotlib.patches import Patch

    fig, ax = _axes(height=0.4 * len(spans) + 1.2)
    origin = min(s.start_time for s in spans)
    total = (max(s.end_time for s in spans) - origin) / 1e6
    for row, s in enumerate(spans):
        failed = sc.ERROR_TYPE in (s.attributes or {})
        width = (s.end_time - s.start_time) / 1e6
        ax.barh(
            row,
            max(width, total / 150),  # keep very short spans visible
            left=(s.start_time - origin) / 1e6,
            height=0.5,
            facecolor=ORANGE if failed else BLUE,
            hatch="//" if failed else None,
            edgecolor="white" if failed else BLUE,
        )
    ax.set_yticks(range(len(spans)), [s.name for s in spans], color=INK)
    ax.invert_yaxis()
    ax.grid(axis="x", color=GRID, lw=0.8)
    ax.set_xlabel(t("waterfall.x"), color=MUTED)
    ax.set_title(t("waterfall.title"), loc="left", color=INK)
    handles = [
        Patch(facecolor=BLUE, label=t("waterfall.ok")),
        Patch(facecolor=ORANGE, hatch="//", edgecolor="white", label=t("waterfall.error")),
    ]
    fig.legend(handles=handles, loc="outside lower right", ncols=2, frameon=False)


def plot_bias(s: SamplingStudy) -> None:
    fig, axes = _axes(height=2.8, ncols=2)
    labels = [t("bias.true"), t("bias.naive"), t("bias.weighted")]
    panels = (
        ("bias.rate", [100 * s.true_rate, 100 * s.naive_rate, 100 * s.weighted_rate]),
        ("bias.p95", [s.true_p95, s.naive_p95, s.weighted_p95]),
    )
    for ax, (key, values) in zip(axes, panels, strict=True):
        ax.barh(labels, values, color=[MUTED, ORANGE, BLUE], height=0.5)
        for i, v in enumerate(values):
            ax.text(v + max(values) * 0.02, i, number(v), va="center", color=INK)
        ax.set_xlim(0, max(values) * 1.15)
        ax.set_xticks([])
        ax.invert_yaxis()
        ax.set_title(t(key), loc="left", color=INK, fontsize=10)
    axes[1].set_yticklabels([])
    fig.suptitle(t("bias.title"), x=0.01, ha="left", color=INK)


def plot_replays(p_mark: float = 0.03) -> None:
    _, ax = _axes()
    p = np.geomspace(0.005, 0.5, 100)
    ax.plot(p, [replays_needed(x) for x in p], color=BLUE, lw=2)
    n = replays_needed(p_mark)
    ax.plot(p_mark, n, "o", color=BLUE, ms=8)
    ax.annotate(t("replays.point", n=n), (p_mark, n), (10, 8), textcoords="offset points")
    ax.set_xscale("log")
    ax.set_yscale("log")
    ticks = [0.005, 0.01, 0.03, 0.1, 0.3]
    ax.set_xticks(ticks, [percent(x, 1 if x < 0.01 else 0) for x in ticks])
    ax.set_yticks([5, 10, 50, 100, 500], ["5", "10", "50", "100", "500"])
    ax.minorticks_off()
    ax.grid(color=GRID, lw=0.8)
    ax.set_xlabel(t("replays.x"), color=MUTED)
    ax.set_ylabel(t("replays.y"), color=MUTED)
    ax.set_title(t("replays.title"), loc="left", color=INK)


def plot_ceiling() -> None:
    _, ax = _axes()
    series = (
        ("Algorithm-Generated", "rules_algorithm_generated", BLUE, "o"),
        ("Hand-Crafted", "rules_hand_crafted", ORANGE, "s"),
    )
    for label, file, color, marker in series:
        ceiling = result(file)["step_ceiling_by_window"]
        x, y = [int(w) for w in ceiling], [100 * v for v in ceiling.values()]
        ax.plot(x, y, color=color, lw=2, marker=marker, ms=8, label=label)
        for xi, yi in zip(x, y, strict=True):
            ax.annotate(f"{yi:.0f}", (xi, yi), (0, 8), textcoords="offset points", ha="center")
    ax.set_xticks([1, 3, 5, 10])
    ax.set_ylim(0, 115)
    ax.set_yticks([0, 25, 50, 75, 100])
    ax.grid(axis="y", color=GRID, lw=0.8)
    ax.set_xlabel(t("ceiling.x"), color=MUTED)
    ax.set_ylabel(t("ceiling.y"), color=MUTED)
    ax.set_title(t("ceiling.title"), loc="left", color=INK)
    ax.legend(frameon=False, loc="lower right")


# --- tables (print them in a cell with `output: asis`) ---------------------------------------


def table(header: Sequence[str], rows: Sequence[Sequence[object]]) -> None:
    print("\n| " + " | ".join(header) + " |")
    print("|---" + "|--:" * (len(header) - 1) + "|")
    for row in rows:
        print("| " + " | ".join(map(str, row)) + " |")
    print()


def rules_table() -> None:
    data = [result("rules_hand_crafted"), result("rules_algorithm_generated")]
    rows: list[list[str]] = [[t("rules.n"), *(str(d["n"]) for d in data)]]
    rows.append([t("rules.mean_steps"), *(number(d["mean_steps"]) for d in data)])
    for key in ("coverage", "symptom_is_cause", "cause_in_window_3", "symptom_before_cause"):
        rows.append([t(f"rules.{key}"), *(percent(d[key]) for d in data)])
    table([t("table.metric"), "Hand-Crafted", "Algorithm-Generated"], rows)


def e2e_table() -> None:
    data = result("e2e")
    shares = {"stored_fraction", "true_failure_rate", "naive_failure_rate"}
    shares |= {"weighted_failure_rate", "max_cost_gap_per_tenant"}
    keys = [k for k in data if f"e2e.{k}" in _labels()]
    rows = [[t(f"e2e.{k}"), percent(data[k], 2) if k in shares else data[k]] for k in keys]
    table([t("table.metric"), t("table.value")], rows)


def _labels() -> dict[str, Any]:
    from .i18n import LABELS

    return LABELS


def verdict_table(verdicts: dict[str, Any]) -> None:
    header = [t(f"table.{k}") for k in ("suspect", "control", "counterfactual", "verdict")]
    rows = [
        [
            f"`{name}`",
            f"{v.control_failures}/{v.runs}",
            f"{v.counterfactual_failures}/{v.runs}",
            t(f"verdict.{v.status}"),
        ]
        for name, v in verdicts.items()
    ]
    table(header, rows)
