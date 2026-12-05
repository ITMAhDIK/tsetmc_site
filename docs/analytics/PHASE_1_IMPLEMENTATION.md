# Phase 1 Implementation

Phase 1 adds a separate v1 ingestion path while retaining legacy v0.

- Migration 002 adds nullable client time, client instance and sequence fields; legacy rows remain explicitly unavailable.
- New ingestion module validates RFC 3339 timestamps, signed int64 sequence, UUIDs, schema versions and existing event allowlist.
- Configurable skew threshold defaults to provisional 300 seconds; suspicious client time is preserved but excluded from effective chronology.
- Canonical payload SHA-256 and per-user transaction advisory lock distinguish safe retries from changed-payload conflicts.
- v1 API returns per-event accepted/duplicate/conflict/rejected results.
- Browser SDK creates one random instance UUID per runtime, monotonic sequence, event UUID and occurrence timestamp; retries retain original objects.
- Queue overflow rejects the new event without evicting older pending events. Retries use exponential backoff, stop after eight consecutive automatic attempts, and preserve the queue for an explicit manual retry. Partial acknowledgements remove only terminally acknowledged events. The queue is memory-only; pagehide sends a best-effort keepalive, but events not acknowledged before a reload/close are not persisted.
- Existing funnel, repeated-path and individual event-history queries now use effective event time, client sequence only within a trusted matching instance, and receive/insertion order as fallback. Cross-instance ordering remains best-effort.\n- Existing Identity, consent, request-size, batch-size and rate-limit boundaries remain.

Known limitations until tests execute: PostgreSQL migration, concurrency, migration-on-existing-data and integration behavior require CI evidence; no performance benchmark is claimed; browser reload intentionally creates a new client_instance_id; legacy route retains v0 summary response semantics.
