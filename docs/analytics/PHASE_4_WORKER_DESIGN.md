# Phase 4 — Worker Design

## Durable handoff

The Phase 3 reconstruction transaction creates or coalesces one Phase 4 job only after it has replaced the timeline projection and persisted the processed reconstruction generation. Event ingestion and Phase 3 reconstruction do not wait for loop detection.

## Claim and lease

- Worker module: `python -m analytics_service.loop_worker`.
- Claims use `FOR UPDATE SKIP LOCKED`.
- Lease duration: 120 seconds.
- Expired running jobs are eligible for reclaim.
- Worker poll interval defaults to 3 seconds and is configurable from 1–60 seconds.
- Each worker has a host/process identifier; no browser/client identifier is used as worker identity.

## Processing

1. Claim one session-scoped job.
2. Load the session, consent and checkpoint.
3. Load at most 100,001 timeline rows to detect a 100,000-entry overflow.
4. Verify the source generation equals the job generation.
5. Partition and analyze the Phase 3 timeline projection.
6. Recheck consent under a row lock before materialization.
7. Replace that session's loop detections, occurrences and evidence inside one transaction.
8. Mark the matching job generation complete only after successful replacement.

## Idempotency and stale generations

Loop IDs are deterministic and the database enforces result uniqueness. Re-running a completed generation replaces the same logical projection rather than adding duplicates. If the timeline checkpoint or job generation changes while a worker is processing, the worker does not overwrite newer results; the job is returned to pending at the current generation.

## Failure and recovery

- Retryable failures use exponential backoff capped at 300 seconds.
- After eight attempts the job is marked failed with a stable error code.
- Candidate/work/input limits are visible failed jobs, not silently truncated success.
- Session deletion cascades jobs and projections.
- Consent is checked again immediately before writing.
- Worker process restart relies on lease expiry and durable job state.

## Deployment and operational limitation

A separate `analytics-loop-worker` service is defined in `docker-compose.saas.production.yml`. It waits for the Analytics migration job, uses the dedicated Analytics database URL, requires TLS verification for remote/production connections, runs read-only with dropped Linux capabilities and uses `restart: unless-stopped`.

The Compose definition is covered by architecture tests, but no real production deployment, secret-manager integration, alert routing or operational smoke test has been executed. The PostgreSQL crash/restart, lease-expiry and multi-worker race matrix is not yet fully executed.
