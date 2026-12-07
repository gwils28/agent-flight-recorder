"""Cross-file invariants that `otelcol validate` cannot see."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from flightrec.redact import PATTERNS

ROOT = Path(__file__).resolve().parents[1]
CONFIG = yaml.safe_load((ROOT / "collector/sampling.yaml").read_text(encoding="utf-8"))


def test_weight_matches_the_baseline_probability():
    policies = {p["name"]: p for p in CONFIG["processors"]["tail_sampling"]["policies"]}
    percentage = policies["baseline"]["probabilistic"]["sampling_percentage"]
    rule = CONFIG["processors"]["transform/weight"]["trace_statements"][1]
    assert float(re.search(r"\"\], ([\d.]+)\)", rule).group(1)) == 100 / percentage
    # `baseline` must come last: the first matching policy is the recorded one.
    assert list(policies)[-1] == "baseline"


def test_masking_patterns_are_the_same_in_both_nets():
    collector = CONFIG["processors"]["redaction/pii"]["blocked_values"]
    assert collector == [p.pattern for _, p in PATTERNS]


def test_no_content_reaches_the_metadata_backends():
    overlay = yaml.safe_load((ROOT / "collector/langfuse.yaml").read_text(encoding="utf-8"))
    for config in (CONFIG, overlay):
        for name, pipeline in config["service"]["pipelines"].items():
            if name != "traces/content":
                assert "otlp_http/vault" not in pipeline["exporters"]
    meta = CONFIG["service"]["pipelines"]["traces/meta"]["processors"]
    assert meta[0] == "transform/strip_content"


def test_strip_rules_do_not_mix_contexts():
    for group in CONFIG["processors"]["transform/strip_content"]["trace_statements"]:
        assert all(f"({group['context']}." in s for s in group["statements"])
