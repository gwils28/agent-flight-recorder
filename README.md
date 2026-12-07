# Agent Flight Recorder

*[Version française](README.fr.md)*

A hands-on course, with a working system, on observability for LLM agents: trace a trajectory with
OpenTelemetry GenAI, sample without biasing your statistics, find the faulty step, and prove the
cause by counterfactual replay.

**[Read the course online](https://gwils28.github.io/agent-flight-recorder/en/)**

## Start here

```bash
make install    # needs uv
make docs       # builds the bilingual course (needs Quarto)
make preview    # http://localhost:8010
make lab        # the exercise: fix six telemetry bugs
```

With Docker, `make up` starts the full stack and `make e2e` checks what each store really received.
`make help` lists every target.

## What is inside

| Part | Where |
|---|---|
| Course, 13 pages, FR and EN | `src/fr/`, `src/en/` |
| Lab with six bugs, tests and solution | `lab/` |
| Instrumentation: `@agent`, `@tool`, retries, deadlines, online detectors | `src/flightrec/instrumentation.py` |
| Two-tier Collector: exact metrics, tail sampling, weights, content separation | `collector/` |
| Encrypted content vault: retention, erasure, access log | `src/flightrec/vault.py` |
| Fault localization: rules, then an LLM on a window | `src/flightrec/localize.py` |
| Counterfactual replay with a control arm | `src/flightrec/replay.py` |
| Docker stack: Tempo, Prometheus, Grafana, optional Langfuse | `deploy/` |

## Results

| Check | Result | Source |
|---|---|---|
| Spans with a wrong tenant, 10,000 concurrent trajectories | 0 | `results/bench.json` |
| Instrumentation overhead per span, P95 | 0.02 ms | `results/bench.json` |
| Failed traces kept, truncated traces, personal data leaks | 100%, 0, 0 | `results/e2e.json` |
| Faulty step within 3 steps of the first visible error (Who&When, Hand-Crafted) | 36% | `results/rules_hand_crafted.json` |

**Not measured yet:** the LLM localizer with a real model (`make eval-live`, costs money), the TRAIL
replay on the real gated dataset, load at 3,000 trajectories/s, and total telemetry cost. The demo
agent and its LLM are simulated.

Terminology: [GLOSSARY.md](GLOSSARY.md). Choices and surprises: [IMPLEMENTATION_NOTES.md](IMPLEMENTATION_NOTES.md).
License: [MIT](LICENSE).
