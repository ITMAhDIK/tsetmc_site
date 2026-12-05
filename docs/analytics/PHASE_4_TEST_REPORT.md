# Phase 4 — Test Report

## Added coverage

### Unit tests

`tests/analytics_service/test_loop_detection.py` covers:
- registered semantic state normalization and exclusion of URL/metadata;
- stable canonical pattern serialization and SHA-256;
- no-loop and single-revisit behavior;
- exact two-state and three-state repeated cycles;
- two-occurrence candidate versus three-occurrence confirmation;
- page navigation without source provenance remaining ambiguous;
- per-client partitioning and best-effort chronology remaining ambiguous;
- sequence-gap handling;
- automatic tab visibility not becoming explicit user action;
- legacy and clock-skew-suspect exclusion;
- missing timestamp duration nullability;
- candidate/work/input limits;
- cycle rotation identity.

### PostgreSQL integration

`test_postgres_integration.py` adds a real PostgreSQL fixture that creates one consented Analytics session, source events, Phase 3 timeline entries, checkpoint and durable Phase 4 job. It executes the real worker, verifies materialized results, deliberately requeues the same generation to check idempotent replacement, verifies self-service retrieval and verifies a second user receives 404.

## Migration and CI

Migration 005 is automatically included by the existing ordered Analytics migration runner. The existing CI workflow is extended to compile the Phase 4 modules and run the synthetic benchmark at 100, 1,000, 10,000 and 100,000 entries in low- and high-repetition modes.

## Not yet claimed

No test is described as passed until the corresponding GitHub Actions run completes successfully. The following remain required if not evidenced by final CI:
- concurrent worker claims and lease expiry;
- process crash/restart during materialization;
- consent withdrawal racing a running worker;
- deletion preventing retries from resurrecting data;
- algorithm-version rebuild and stale-generation races;
- actual worker recovery time and production DB query latency;
- real-browser validation.

Synthetic benchmark measurements are process-local engineering observations, not production capacity or SLO evidence.
