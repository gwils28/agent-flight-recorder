from __future__ import annotations

import pytest

from flightrec import semconv as sc
from flightrec.datasets import fixture, iso_duration_ns, step_agent, trail_to_case, trail_to_spans
from flightrec.evals import evaluate_localizers, evaluate_rules, wilson
from flightrec.localize import Case, MockJudge, all_at_once, first_suspect, trace_first
from flightrec.redact import redact
from flightrec.sampling import replays_needed, simulate, weighted_quantile

TRAIL = {
    "trace_id": "a" * 32,
    "spans": [
        {
            "span_id": "1" * 16,
            "parent_span_id": None,
            "span_name": "main",
            "timestamp": "2025-03-19T16:00:00.000000Z",
            "duration": "PT1M2.5S",
            "status_code": "Unset",
            "span_attributes": {"openinference.span.kind": "AGENT"},
            "child_spans": [
                {
                    "span_id": "2" * 16,
                    "parent_span_id": "1" * 16,
                    "span_name": "LLM: call",
                    "timestamp": "2025-03-19T16:00:01.000000Z",
                    "duration": "PT2S",
                    "status_code": "Error",
                    "span_attributes": {
                        "openinference.span.kind": "LLM",
                        "llm.token_count.prompt": 10,
                        "input.value": "secret prompt",
                    },
                    "child_spans": [],
                }
            ],
        }
    ],
}


def test_weighting_removes_the_sampling_bias():
    s = simulate(n=200_000)
    assert s.naive_rate > 10 * s.true_rate
    assert s.weighted_rate == pytest.approx(s.true_rate, abs=0.002)
    assert s.weighted_p95 == pytest.approx(s.true_p95, rel=0.05)


def test_small_estimators():
    assert replays_needed(0.03) == 99
    assert weighted_quantile([3, 1, 2], [1, 1, 8], 0.5) == 2
    lo, hi = wilson(29, 58)
    assert (lo + hi) / 2 == pytest.approx(0.5) and hi - lo == pytest.approx(0.25, abs=0.02)


def test_redaction():
    raw = {"mail": ["a.b@c.fr"], "card": 4111111111111111, "n": 42, "ok": True}
    assert redact(raw) == {"mail": ["[EMAIL]"], "card": "[CARD]", "n": 42, "ok": True}
    assert redact("FR76 3000 6000 0112 3456 7890 189.") == "[IBAN]."


def test_first_suspect_ignores_the_human_question():
    steps = (("human", "I cannot log in"), ("A", "ok"), ("B", "same"), ("B", "same"))
    assert first_suspect(Case("c", "q", steps)) == 3
    assert first_suspect(Case("c", "q", steps[:3])) is None


def test_invalid_judge_output_is_counted_not_raised():
    class Broken:
        def complete(self, system, user):
            return "no json here", 10, 0.1

    assert all_at_once(Broken(), fixture(1)[0]).step is None


def test_trace_first_reads_fewer_tokens():
    result = evaluate_localizers(fixture(), MockJudge)
    assert result["token_ratio"] < 0.5
    assert trace_first(MockJudge(), fixture(1)[0]).step is not None


def test_rules_on_fixture():
    rules = evaluate_rules(fixture())
    assert rules["coverage"] == rules["symptom_is_cause"] == 0.7  # true by construction


def test_who_and_when_agent_names():
    assert step_agent({"name": None, "role": "Orchestrator (-> WebSurfer)"}) == "Orchestrator"
    assert step_agent({"name": "Coder_Expert", "role": "user"}) == "Coder_Expert"


def test_trail_conversion_rebases_time_and_maps_names():
    assert iso_duration_ns("PT1M2.5S") == 62_500_000_000
    root, child = trail_to_spans(TRAIL, now_ns=10**18)
    assert root.end_time == 10**18
    assert child.start_time - root.start_time == 10**9
    assert child.parent.span_id == root.context.span_id
    assert child.attributes[sc.OPERATION] == "chat"
    assert child.attributes[sc.INPUT_TOKENS] == 10
    assert child.attributes[sc.INPUT_MESSAGES] == "secret prompt"
    assert not child.status.is_ok


def test_trail_gold_step_is_the_earliest_annotation():
    case = trail_to_case(TRAIL, {"errors": [{"location": "2" * 16}]})
    assert case.gold_step == 1
    assert trail_to_case(TRAIL, {"errors": []}) is None
