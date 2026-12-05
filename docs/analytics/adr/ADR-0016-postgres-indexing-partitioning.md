# ADR 0016 — PostgreSQL Indexing and Partitioning Strategy

- Status: Accepted
- Date: 2026-12-05
- Scope: Analytics target architecture; no implementation in Phase 0.

## Context and problem
Analytics events are time-oriented and high write volume; indexes add write amplification and partitioning changes uniqueness constraints.

## Decision
Add indexes only after real query plans/benchmarks. Consider time partitioning only when volume/retention justify it and global idempotency is solved.

## Alternatives considered
Partition immediately or index every filter; rejected without workload evidence.

## Consequences
Avoids premature complexity; requires representative EXPLAIN ANALYZE BUFFERS and load tests.

## Risks
Compatibility, privacy, operational and performance risks must be tested before production rollout. This ADR records a design decision, not proof of implementation.
