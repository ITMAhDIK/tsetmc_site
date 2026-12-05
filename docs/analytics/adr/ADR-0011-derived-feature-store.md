# ADR 0011 — Derived Feature Store

- Status: Accepted for target
- Date: 2026-12-05
- Scope: Analytics target architecture; no implementation in Phase 0.

## Context and problem
Repeated raw scans are expensive and feature definitions evolve.

## Decision
Store versioned session/user/day features separately with source watermark and algorithm version; rebuild and delete on withdrawal.

## Alternatives considered
Embed feature fields in raw event rows; rejected because definitions and lifecycle differ.

## Consequences
Adds compute/storage but enables reproducibility and deletion.

## Risks
Compatibility, privacy, operational and performance risks must be tested before production rollout. This ADR records a design decision, not proof of implementation.
