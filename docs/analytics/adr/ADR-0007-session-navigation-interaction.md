# ADR 0007 — Session, Navigation and Interaction Separation

- Status: Accepted for target; timeout needs review
- Date: 2026-12-05
- Scope: Analytics target architecture; no implementation in Phase 0.

## Context and problem
Identity auth session, behavioral session, navigation and interaction represent different lifecycles.

## Decision
Model them separately. Analytics session is Analytics-owned; navigation and interaction IDs correlate events. Proposed inactivity 30m requires product validation.

## Alternatives considered
Reuse Identity session as behavioral session; rejected because auth lifetime differs from activity.

## Consequences
Better journey semantics; adds worker/model complexity. Timeout is NEEDS_REVIEW.

## Risks
Compatibility, privacy, operational and performance risks must be tested before production rollout. This ADR records a design decision, not proof of implementation.
