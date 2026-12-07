from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

import pytest
from cryptography.fernet import Fernet
from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans

from flightrec import semconv as sc
from flightrec.demo import BACKENDS, VPN_OUTAGE, Backend, MockLLM, is_failure, support_agent
from flightrec.instrumentation import ReplayDivergence
from flightrec.localize import MockJudge, localize_trace
from flightrec.replay import Recording, ReplaySession, confirm, fisher_one_sided, replay
from flightrec.vault import Vault, make_server, parse_otlp


def run(user_msg, llm):
    return support_agent(user_msg, llm, tenant="replay")


@pytest.fixture
def stored(spans, monkeypatch):
    """OTLP bytes of a recorded trajectory, for a given backend."""
    monkeypatch.setenv(sc.CAPTURE_ENV, "SPAN_ONLY")

    def record(backend):
        BACKENDS["r"] = backend
        support_agent("VPN down", MockLLM(), tenant="acme", run_id="r", conversation_id="c/1")
        BACKENDS.clear()
        return encode_spans(spans.get_finished_spans()).SerializeToString()

    return record


def test_replay_never_calls_real_tools(stored):
    recording = Recording.from_spans(parse_otlp(stored(Backend(stale_cache=True))))
    # The live backend is healthy again: a real call would change the answer.
    assert replay(run, recording) == "reset_password"


def test_recorded_tool_failure_is_replayed(stored):
    recording = Recording.from_spans(parse_otlp(stored(Backend(crash=True))))
    assert replay(run, recording).startswith("escalate")


def test_unknown_call_stops_the_replay(stored):
    recording = Recording.from_spans(parse_otlp(stored(Backend())))
    with pytest.raises(ReplayDivergence):
        ReplaySession(recording).tool_result("delete_user", {})


def test_counterfactual_confirms_only_the_real_cause(stored):
    recording = Recording.from_spans(parse_otlp(stored(Backend(stale_cache=True))))
    ids = {t.name: t.span_id for t in recording.tools}
    good = confirm(run, recording, ids["get_incidents"], VPN_OUTAGE, MockLLM, is_failure)
    bad = confirm(run, recording, ids["get_account"], {"status": "x"}, MockLLM, is_failure)
    assert (good.status, good.control_failures, good.counterfactual_failures) == ("confirmed", 5, 0)
    assert bad.status == "not_confirmed"


def test_control_arm_rejects_a_lucky_resampling(stored):
    """The failure vanishes on any rerun: without a control arm, any suspect is 'confirmed'."""
    recording = Recording.from_spans(parse_otlp(stored(Backend(stale_cache=True))))

    class Lucky(MockLLM):
        def chat(self, messages):
            return {"role": "assistant", "content": "link_incident"}, 1, 1

    suspect = next(t.span_id for t in recording.tools if t.name == "get_account")
    verdict = confirm(run, recording, suspect, {}, Lucky, is_failure)
    assert (verdict.control_failures, verdict.counterfactual_failures) == (0, 0)
    assert verdict.status == "not_confirmed"


def test_fisher_matches_hand_computation():
    assert fisher_one_sided(5, 0, 5) == pytest.approx(1 / 252)
    assert fisher_one_sided(0, 0, 5) == 1


def test_vault_encrypts_expires_erases_and_audits(stored, tmp_path):
    spans = parse_otlp(stored(Backend()))
    path = tmp_path / "v.db"
    vault = Vault(str(path), Fernet.generate_key())
    vault.store(spans)
    assert b"VPN down" not in path.read_bytes()
    trace_id = spans[0].trace_id
    assert len(vault.read(trace_id, "alice")) == 6
    assert vault.erase("c/1", "dpo") == 6
    assert vault.read(trace_id, "alice") == []
    assert [row[:2] for row in vault.audit_log()] == [
        ("alice", "read"),
        ("dpo", "erase"),
        ("alice", "read"),
    ]
    vault.store(spans)
    vault._retention_s = -1
    assert vault.read(trace_id, "alice") == []  # expired even before the purge runs
    assert vault.purge() == 6


def test_vault_http_requires_tokens(stored):
    body = stored(Backend())
    vault = Vault(":memory:", Fernet.generate_key())
    server = make_server(vault, "127.0.0.1", 0, "ingest", {"alice": "a-token"})
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"

    def call(method, path, token, data=None):
        headers = {"Authorization": f"Bearer {token}"}
        request = urllib.request.Request(base + path, data, headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as exc:
            return exc.code, b""

    trace_id = parse_otlp(body)[0].trace_id
    try:
        assert call("POST", "/v1/traces", "a-token", body)[0] == 401
        assert call("POST", "/v1/traces", "ingest", b"\xff\xff")[0] == 400
        assert call("POST", "/v1/traces", "ingest", body)[0] == 200
        assert call("GET", f"/traces/{trace_id}", "ingest")[0] == 401
        assert len(json.loads(call("GET", f"/traces/{trace_id}", "a-token")[1])) == 6
        status, answer = call("DELETE", "/conversations/c%2F1", "a-token")
        assert (status, json.loads(answer)) == (200, {"erased_spans": 6})
    finally:
        server.shutdown()
        server.server_close()


def test_regulated_content_never_goes_to_an_external_model(stored):
    spans = parse_otlp(stored(Backend(crash=True)))
    with pytest.raises(PermissionError):
        localize_trace(spans, MockJudge(), regulated=frozenset({"acme"}))
    diagnosis, span = localize_trace(spans, MockJudge())
    assert span is not None and diagnosis.step is not None
