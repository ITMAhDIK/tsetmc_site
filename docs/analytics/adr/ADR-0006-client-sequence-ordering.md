# ADR 0006 — Client Sequence and Ordering

- Status: Accepted for target
- Date: 2026-12-05
- Scope: Analytics target architecture; no implementation in Phase 0.

## Context and problem
DB event_order only orders inserts; it cannot restore order within delayed batches or across tabs.

## Decision
Use random client_instance_id plus monotonic client_sequence per instance. Keep event_order as server insertion tie-break.

## Alternatives considered
One global client sequence; rejected because multiple tabs cannot coordinate safely.

## Consequences
Deterministic per-instance order; cross-instance chronology remains best-effort.

## Risks
Compatibility, privacy, operational and performance risks must be tested before production rollout. This ADR records a design decision, not proof of implementation.
