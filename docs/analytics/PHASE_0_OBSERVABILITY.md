# Phase 0 — Observability and Operations

## Metrics

| Metric | Type / dimensions | Purpose |
|---|---|---|
| analytics_ingestion_events_total | counter by result/event/schema | accepted, rejected, duplicate |
| analytics_ingestion_batch_size | histogram | batch behavior |
| analytics_ingestion_request_duration_seconds | histogram by status | API latency |
| analytics_ingestion_rejected_total | counter by reason code | validation/consent |
| analytics_duplicate_events_total | counter by conflict kind | retry quality |
| analytics_identity_introspection_duration_seconds | histogram by result | Identity dependency |
| analytics_db_pool_wait_seconds | histogram | pool saturation |
| analytics_db_write_duration_seconds | histogram | persistence latency |
| analytics_queue_backlog | gauge by worker | backlog |
| analytics_queue_oldest_age_seconds | gauge | processing lag |
| analytics_worker_failures_total | counter by worker/reason | failures |
| analytics_worker_processing_lag_seconds | gauge | freshness |
| analytics_timeline_query_duration_seconds | histogram | query performance |
| analytics_retention_deleted_total | counter by data class | retention |
| analytics_clock_skew_total | counter by classification | clock quality |
| analytics_semantic_id_missing_total | counter by field/event | instrumentation quality |
| analytics_metadata_rejected_total | counter by reason | schema abuse |

Never use user_id, session_id, email, phone, URL or free text as metric labels.

## Logging and correlation

Structured JSON logs: timestamp, service, environment, severity, request_id, trace_id, operation, status, duration_ms and sanitized reason code. Never log request bodies, raw events, tokens, cookies, IP, user-agent, query strings, typed text, metadata values or secrets. Generate correlation IDs at the server edge and propagate to Identity. Worker jobs carry watermark/job ID and algorithm version, not browser credentials.

## Health and alerting

Liveness checks process only. Readiness checks dedicated Analytics DB/schema (current /ready). Alert on elevated 5xx/429, rejection spikes, Identity timeouts, DB pool saturation, queue backlog/age, worker failures, stale aggregates, retention failures, clock-skew spikes, backup failure and restore-check failure. Numeric thresholds and paging policy require baseline benchmarks and operational ownership; NEEDS_REVIEW.

## Backup and recovery

Repository contains Analytics backup, restore verification and offsite backup scripts plus systemd timer/service definitions and monitoring files. Their existence is not proof of successful production restore. Audit secret provisioning, retention and restore logs before relying on them. Define RPO/RTO with business owner. Rehearse restore into isolated DB; verify migration ledger, counts/checksums, event-order uniqueness, consent, audit immutability and deletion tombstones. Apply deletion markers before re-enabling workers.

Create separate dashboards for API/Identity, PostgreSQL, event quality, queue/workers, reporting freshness, privacy/deletion and backup/restore. General operations dashboards must not show individual timeline content.
