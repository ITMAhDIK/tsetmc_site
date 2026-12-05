# Phase 6 — Worker and Backfill

## Worker
Command: python -m analytics_service.feature_store.worker
Production Compose service: analytics-feature-worker.
Configuration: ANALYTICS_DATABASE_URL and optional ANALYTICS_FEATURE_WORKER_IDLE_SECONDS (0.1–60 seconds).

The worker discovers missing session/timeline/Phase 5 generation combinations, claims jobs with SKIP LOCKED, renews a 180-second lease every 60 seconds on a separate connection, bounds timeline reads at 100,000 rows, rechecks consent and source generations inside the publication transaction, and uses bounded retries with exponential backoff.

## Publication
One transaction inserts the complete session and semantic-scope materializations and their values, supersedes prior snapshots and marks the job complete. A source-generation mismatch cancels the stale job. No partial feature set is visible.

## Backfill
Module: analytics_service/feature_store/backfill.py

Commands:
- Dry run: `python -m analytics_service.feature_store.backfill --from 2026-01-01T00:00:00Z --to 2026-03-01T00:00:00Z --dry-run --batch-size 100`
- Enqueue current-version work: `python -m analytics_service.feature_store.backfill --from 2026-01-01T00:00:00Z --to 2026-03-01T00:00:00Z --batch-size 100`
- Resume an interrupted/failed scan: `python -m analytics_service.feature_store.backfill --resume BACKFILL_UUID`
- Cancel a scan and its queued/running jobs: `python -m analytics_service.feature_store.backfill --cancel BACKFILL_UUID`
- Inspect progress: `python -m analytics_service.feature_store.backfill --status BACKFILL_UUID`

The date window is timezone-aware and limited to 90 days; a backfill is capped at 50,000 eligible sessions and batch size at 500. Checkpoints use a stable (started_at, session_id) cursor. Dry-run scans without enqueueing. Actual backfills enqueue only the current computation version and store backfill_id in each created job for cancellation and retry. A backfill status of completed means scanning/enqueueing is complete; feature materialization completion remains visible in analytics_feature_jobs and must be monitored separately. The CLI uses the Analytics DB URL and verifies ANALYTICS_EXPECTED_DATABASE_NAME when configured.
