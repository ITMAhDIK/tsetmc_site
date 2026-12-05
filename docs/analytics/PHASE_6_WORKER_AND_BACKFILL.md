# Phase 6 — Worker and Backfill

## Worker
Command: python -m analytics_service.feature_store.worker
Production Compose service: analytics-feature-worker.
Configuration: ANALYTICS_DATABASE_URL and optional ANALYTICS_FEATURE_WORKER_IDLE_SECONDS (0.1–60 seconds).

The worker discovers missing session/timeline/Phase 5 generation combinations, claims jobs with SKIP LOCKED, renews a 180-second lease every 60 seconds on a separate connection, bounds timeline reads at 100,000 rows, rechecks consent and source generations inside the publication transaction, and uses bounded retries with exponential backoff.

## Publication
One transaction inserts the complete session and semantic-scope materializations and their values, supersedes prior snapshots and marks the job complete. A source-generation mismatch cancels the stale job. No partial feature set is visible.

## Backfill
The migration provides bounded date-range backfill and checkpoint tables, but dry-run orchestration, cancellation, progress API, resume/retry commands and audit workflow are not yet implemented. Do not treat schema presence as a completed backfill capability.
