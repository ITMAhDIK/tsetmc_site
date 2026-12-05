# ADR 0014 — Retention and Deletion

- Status: Accepted in principle; legal periods need review
- Date: 2026-12-05
- Scope: Analytics target architecture; no implementation in Phase 0.

## Context and problem
Raw events currently default to 365 days; consent history/audit are append-only; derived data does not yet exist.

## Decision
Define separate retention by data class. Withdrawal deletes identifiable raw and derived rows; immutable evidence retention requires legal approval; deletion tombstones prevent resurrection.

## Alternatives considered
One retention period for all tables; rejected because evidence and behavioral data differ.

## Consequences
Needs legal sign-off, restore/replay deletion checks and deletion observability.

## Risks
Compatibility, privacy, operational and performance risks must be tested before production rollout. This ADR records a design decision, not proof of implementation.
