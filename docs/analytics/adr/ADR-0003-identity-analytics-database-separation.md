# ADR 0003 — Identity and Analytics Database Separation

- Status: Accepted for target boundary
- Date: 2026-12-05
- Scope: Analytics target architecture; no implementation in Phase 0.

## Context and problem
Identity and Analytics have different owners, threat surfaces and lifecycles. Sharing tables would create credential exposure and coupling.

## Decision
Keep separate PostgreSQL databases. Analytics uses private Identity introspection only; no direct table reads or cross-database FKs.

## Alternatives considered
Shared database; rejected because it weakens least privilege and independent lifecycle.

## Consequences
Independent deployment and failure isolation; service calls add latency and require fail-closed behavior.

## Risks
Compatibility, privacy, operational and performance risks must be tested before production rollout. This ADR records a design decision, not proof of implementation.
