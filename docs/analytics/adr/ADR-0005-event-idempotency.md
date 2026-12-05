# ADR 0005 — Event Idempotency Strategy

- Status: Accepted with implementation gap
- Date: 2026-12-05
- Scope: Analytics target architecture; no implementation in Phase 0.

## Context and problem
Browser retries are expected and current unique key is user_id + client_event_id.

## Decision
Use authenticated subject + client_event_id. Same payload is duplicate; different payload is conflict and must be surfaced.

## Alternatives considered
Client-generated event_id alone; rejected because server canonical identity and subject scope are needed.

## Consequences
Exactly-once effects are approximated through idempotent writes; payload digest/conflict handling is still required.

## Risks
Compatibility, privacy, operational and performance risks must be tested before production rollout. This ADR records a design decision, not proof of implementation.
