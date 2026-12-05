# Phase 5 — UX Friction Taxonomy

## Versioning

- Taxonomy: `ux-friction-taxonomy-v1`
- Detector: `ux-friction-v1`
- Implemented policy: `repeated-click-burst-3-in-2s-v1`
- Identifiers are stable lowercase snake_case.
- The taxonomy describes observed product signals, not user emotions.

## Signal inventory

| Signal code | Status | Required evidence | Current classification |
|---|---|---|---|
| `repeated_click_burst` | Implemented | 3+ trusted explicit user clicks, same registered target/client, within 2 seconds, gap-free | candidate / low |
| `dead_click_candidate` | Deferred | Expected-outcome contract and correlated click/outcome observation window | Not emitted |
| `repeated_validation_error` | Deferred | Real producer, registered form/field code, allow-listed reason and completion signal | Not emitted |
| `repeated_failed_search` | Deferred | Search submit plus correlated outcome/result code | Not emitted |
| `filter_adjustment_without_outcome` | Deferred | Safe state-change evidence and correlated outcome/task completion | Not emitted |
| `loading_delay` | Deferred | Correlated loading start and completion/timeout with trusted timestamps | Not emitted |
| `navigation_abandonment` | Deferred | Explicit task lifecycle and observed session/task end | Not emitted |
| `loop_associated_friction` | Context only | Valid Phase 4 loop plus an independent Phase 5 finding | Never a standalone finding |

## Classification model

Supported persisted classifications are schema-ready for:
- `candidate`
- `probable`
- `confirmed_technical_failure`
- `ambiguous`
- `incomplete`
- `insufficient_evidence`
- `suppressed`

Only `candidate` is emitted by the current detector. No numeric confidence score is produced.

## Severity

Only `low` is assigned to the implemented repeated-click candidate. Medium/high/critical are not inferred without measurable task impact and reliable failure evidence. Severity and evidence classification remain separate fields.

## Deduplication

The current finding identity is deterministic from session, client instance, signal code, semantic target, exact evidence event IDs, detector version and policy version. Reprocessing the same source generation atomically replaces the session projection.
