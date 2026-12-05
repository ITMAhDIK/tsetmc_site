# ADR 0013 — User-Level Timeline Access Control

- Status: Accepted
- Date: 2026-12-05
- Scope: Analytics target architecture; no implementation in Phase 0.

## Context and problem
Individual behavior timelines are more sensitive than cohort aggregates.

## Decision
Require analytics.users.read, superadmin, recent MFA, bounded time/page limits and audit every access. Identity claims are authoritative.

## Alternatives considered
Reuse analytics.read; rejected due excessive privilege.

## Consequences
Adds admin friction and audit requirements; fail closed if audit cannot be written.

## Risks
Compatibility, privacy, operational and performance risks must be tested before production rollout. This ADR records a design decision, not proof of implementation.
