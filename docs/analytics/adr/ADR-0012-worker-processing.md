# ADR 0012 — Worker and Processing Architecture

- Status: Accepted for target
- Date: 2026-12-05
- Scope: Analytics target architecture; no implementation in Phase 0.

## Context and problem
Ingestion must not wait for loops, timeline materialization or feature aggregation.

## Decision
Persist event and durable processing handoff; async idempotent workers with bounded concurrency, checkpoints, retries and dead-letter handling.

## Alternatives considered
Synchronous processing inside POST; rejected due latency and failure coupling.

## Consequences
Requires queue/outbox operations, backlog metrics and recovery tests.

## Risks
Compatibility, privacy, operational and performance risks must be tested before production rollout. This ADR records a design decision, not proof of implementation.
