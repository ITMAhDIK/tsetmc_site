# ADR 0010 — Raw Event Storage Strategy

- Status: Accepted
- Date: 2026-12-05
- Scope: Analytics target architecture; no implementation in Phase 0.

## Context and problem
Raw events are the source for replay and derived journey analysis.

## Decision
Keep append-oriented minimized raw events with immutable identity/time provenance and forward-only schema evolution.

## Alternatives considered
Update raw events in place; rejected because it harms auditability and replay.

## Consequences
Storage grows until retention; derived views are rebuildable.

## Risks
Compatibility, privacy, operational and performance risks must be tested before production rollout. This ADR records a design decision, not proof of implementation.
