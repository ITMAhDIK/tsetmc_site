# ADR 0009 — Consent and Privacy Model

- Status: Accepted
- Date: 2026-12-05
- Scope: Analytics target architecture; no implementation in Phase 0.

## Context and problem
Current system is explicit opt-in and authenticated-only; withdrawal clears raw events and rate state.

## Decision
Default deny; fresh opt-in on version change; no guest tracking; stop local capture immediately and delete identifiable raw/derived data on withdrawal.

## Alternatives considered
Implicit consent or anonymous tracking; rejected pending separate legal review.

## Consequences
Protects user choice; deletion must cover future derived data and replay.

## Risks
Compatibility, privacy, operational and performance risks must be tested before production rollout. This ADR records a design decision, not proof of implementation.
