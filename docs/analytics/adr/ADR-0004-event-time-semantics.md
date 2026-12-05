# ADR 0004 — Event Time vs Receive Time

- Status: Accepted
- Date: 2026-12-05
- Scope: Analytics target architecture; no implementation in Phase 0.

## Context and problem
Current occurred_at is server-assigned and event_order is insertion order. Neither represents browser occurrence time for delayed batches.

## Decision
Keep client_occurred_at, received_at and event_order as separate fields; preserve source time and validate skew.

## Alternatives considered
Overwrite client time with server time; rejected because it destroys occurrence evidence.

## Consequences
More accurate journeys; requires skew policy and legacy compatibility.

## Risks
Compatibility, privacy, operational and performance risks must be tested before production rollout. This ADR records a design decision, not proof of implementation.
