# Phase 1 Implementation

Phase 1 adds a schema-versioned ingestion path while retaining legacy v0 compatibility at the existing Analytics events API path.

## Implemented

- Additive migration 002 adds nullable client time, client instance and sequence fields; legacy rows remain explicitly unavailable.
- Event validation enforces RFC 3339 timezone-aware timestamps, signed int64 sequence, UUIDs, schema versions and the existing event allowlist.
- Configurable skew threshold defaults to provisional 300 seconds; suspicious client time is preserved but excluded from effective chronology.
- Canonical payload SHA-256 and per-user transaction advisory lock distinguish safe retries from changed-payload conflicts.
- The API returns per-event accepted/duplicate/conflict/rejected results for v1. Legacy v0 keeps the previous summary response for normal accepted/duplicate batches.
- Browser SDK creates one cryptographically random instance UUID per runtime, monotonic sequence starting at 1, event UUID and occurrence timestamp; retries retain the original event objects.
- Queue overflow rejects the new event without evicting older pending events. Automatic retries use exponential backoff and stop after eight consecutive failures; manual flush can restart the retry cycle.
- Partial acknowledgements remove only terminally acknowledged events.
- The queue is memory-only; pagehide sends a best-effort keepalive, but events not acknowledged before reload/close are not persisted.
- Existing funnel, repeated-path and individual event-history queries use effective event time, client sequence only within a trusted matching instance, and receive/insertion order as fallback. Cross-instance ordering remains best-effort.
- Existing Identity, consent, request-size, batch-size and rate-limit boundaries remain in place.
- Aggregate privacy-safe logs track accepted, duplicate, conflict, rejected, legacy, invalid timestamp, unsupported version, clock-skew and database transaction timing without logging event payloads.

## CI verification

Final GitHub Actions run: 47545866388 (SUCCESS).

- Browser SDK / SaaS Node tests: 25 passed.
- Analytics unit + PostgreSQL integration + Analytics architecture tests: 80 passed.
- Full repository suite: 625 passed, 5 skipped.
- Fresh migration and migration against an existing legacy database: passed.
- Synthetic PostgreSQL benchmark: five scenarios, zero failed requests.

Detailed evidence and benchmark percentiles are in PHASE_1_TEST_REPORT.md.

## Remaining limitations

- The ±300-second skew threshold remains provisional and configurable.
- Cross-instance ordering is best-effort, not a total chronological guarantee.
- The SDK queue is memory-only; unacknowledged events may be lost on reload/close.
- The CI benchmark is a synthetic 1,000-event-per-scenario baseline, not production-scale capacity or soak evidence.
- Legacy v0 support remains enabled until adoption evidence and explicit deprecation approval.
