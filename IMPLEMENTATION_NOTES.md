# Implementation notes

Differences from the initial draft (2026-W49), and why.

| Draft | Here | Reason |
|---|---|---|
| One `tail_sampling` per pipeline | One sampler, then `forward` connectors | Half the memory, both paths always agree |
| Content path keeps spans with messages only | Also keeps tool arguments and results | Replay needs tool outputs |
| `sampling.weight` left to the reader | `recordpolicy` feature gate + `transform` | The recorded policy gives the inclusion probability |
| Detectors in a stream consumer | In process, on the root span | A consumer after the Collector acts after the decision |
| `record_exception` on failures | `error.type` only | Exception messages often contain personal data |
| Agent name read from `name` or `role` | Normalized (`Orchestrator (thought)` is `Orchestrator`) | Hand-Crafted has no `name`; right answers counted as wrong |
| Counterfactual replay | Plus a control arm and Fisher's exact test | A lucky resampling would confirm any suspect |
| LangGraph checkpoints | Replay from recorded outputs | The W48 code is not part of this repository |

## Verified

- `semantic-conventions-genai` v0.1.0 exists (released 2026-11-21). It asks for structured content
  attributes. We keep JSON strings, so that the Collector regexes and the vault see plain text.
- Who&When `mistake_step` is 0-based: the annotated agent matches in 173 of 184 cases (34 if shifted).

## Found by `make e2e`, not by `otelcol validate`

1. A flat OTTL list mixing `span` and `spanevent` paths removed no content. Splitting it into one
   group per context fixed it, which is consistent with context inference picking `spanevent`.
2. The `sum` connector v0.166.0 adds the value once per grouping attribute (`increment` in `sum.go`):
   token totals doubled. Worth an upstream issue.
3. Delta sums sent straight to the Prometheus exporter are not accumulated: `delta_to_cumulative`.

## Open points

- TRAIL parsing (nested `child_spans`, ISO 8601 durations, `labels.errors[].location`) was written
  from memory of the format and tested on a hand-made example only.
- The definition of done asks that 80% of "confirmed" diagnoses hold on 30 incidents: not evaluated,
  it needs real incidents.
