# ADR 0015 — Feature Flags and Rollback

- Status: Accepted for target
- Date: 2026-12-05
- Scope: Analytics target architecture; no implementation in Phase 0.

## Context and problem
New journey features must be independently reversible without changing market or auth behavior.

## Decision
Flags default off, scoped by environment/cohort/role, audited and independently controlled. Roll back by disabling capability; migrations remain forward-only.

## Alternatives considered
Coupled all-or-nothing flag; rejected because one feature should not force others on.

## Consequences
Requires flag governance and dependency checks; not yet implemented.

## Risks
Compatibility, privacy, operational and performance risks must be tested before production rollout. This ADR records a design decision, not proof of implementation.
