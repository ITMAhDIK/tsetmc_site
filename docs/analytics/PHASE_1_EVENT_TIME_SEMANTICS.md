# Phase 1 Event-Time Semantics

client_occurred_at is the nullable original browser-reported RFC 3339 instant. received_at is server receive time. occurred_at remains the effective analytical time for existing reports: validated client time when trusted, otherwise received_at. event_order is the database insertion sequence only. client_sequence is a non-negative signed int64, starts at 1 for each runtime instance, increases monotonically only within that instance, and may contain gaps.

v0 legacy events have unavailable client time, instance and sequence; these are not synthesized. v1 requires all four client fields. Unknown versions are rejected. Both versions use POST /analytics/events.

The default ANALYTICS_MAX_CLOCK_SKEW_SECONDS is 300 seconds (provisional ±5 minutes), configurable from 30 to 3600. Within-window past/future values are trusted. Outside-window values are retained, marked clock_skew_suspect, and excluded from trusted chronology; occurred_at falls back to received_at. Missing, malformed, timezone-naive or over-precision v1 timestamps are rejected. v0 is legacy_unavailable. Calibration must use aggregate observed offsets and reviewed deployment configuration; historical rows are never rewritten.

Within an instance, sort by trusted occurred_at, then client_sequence; received_at and event_order provide deterministic fallback/diagnostics. For suspicious timestamps, use received_at then event_order. Across instances, sequence is incomparable and chronology is best-effort.

Canonicalization v1 serializes an explicit allowlist with sorted JSON keys, compact separators and SHA-256. It excludes server fields and normalizes timestamps to UTC microseconds. Same key/hash is duplicate; changed hash is conflict. Old v0 rows without hashes match only strictly equivalent v0 payloads.

SDK retains original event objects and identities until per-event acknowledgement. Accepted, duplicate, conflict and permanent rejected outcomes are terminal. Missing results and transport errors remain queued. Automatic retries use exponential backoff capped at 60 seconds and stop after eight consecutive failures; a manual flush restarts the retry cycle. Queue is bounded at 200 by default; overflow rejects the new event and increments a diagnostic counter rather than silently dropping older events. The queue is memory-only: pagehide attempts a keepalive flush, but unacknowledged items are lost on reload/close rather than written to persistent browser storage. Withdrawal disables capture and clears local queue immediately.
