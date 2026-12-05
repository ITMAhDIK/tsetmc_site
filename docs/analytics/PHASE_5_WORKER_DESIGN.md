# Phase 5 — Worker Design

## Process

Run with `python -m analytics_service.friction.worker`. The process uses the dedicated Analytics database, verifies the expected database name, requires hostname-verified TLS for remote/production connections, and is defined as a separately supervised Compose service.

## Durable lifecycle

1. Claim a pending or expired-lease job with `FOR UPDATE SKIP LOCKED`.
2. Load one bounded session timeline and current Phase 3 checkpoint.
3. Read only the allow-listed click source marker from the raw source event.
4. Load Phase 4 occurrences only when the friction job's loop generation matches the checkpoint; validate job state, versions, chronology and occurrence evidence.
5. Run deterministic detection.
6. Recheck consent under `FOR SHARE`, lock the friction job and verify source generations and live lease.
7. Atomically replace findings/evidence and complete the job.
8. Retry unexpected failures with bounded exponential backoff; fail deterministic bound violations visibly.

## Concurrency and recovery

- One unique job per Analytics session.
- Worker claims use `SKIP LOCKED`.
- Lease duration: 180 seconds, exceeding the detector's 120-second hard processing ceiling to leave room for PostgreSQL reads and atomic persistence.
- Retry limit: 8; backoff capped at 300 seconds.
- Detector processing budget: 30 seconds by default; configurable between 0.1 and 120 seconds. A time-bound violation fails the job visibly.
- Duplicate delivery is idempotent by deterministic finding keys and transactional replacement.
- Expired leases are reclaimable by another worker.
- When Phase 4 claims a rebuild, it first deletes Phase 5 findings that may contain old loop context and clears the Phase 5 loop generation. The independent Phase 5 job remains pending and can run without loop context if Phase 4 fails.
- A Phase 4 completion requeues Phase 5 at the same timeline generation so late loop context is incorporated.
- Consent withdrawal and retention invalidation prevent stale findings from remaining visible.

## Operational limits

The Compose service definition and worker logic are covered by tests. A real production deployment, alert routing, secret-manager integration and production PostgreSQL load test are not claimed. Structured logs contain counts, versions, result and elapsed time only; no event IDs, user IDs, targets, metadata or content.
