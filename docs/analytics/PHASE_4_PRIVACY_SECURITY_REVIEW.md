# Phase 4 — Privacy and Security Review

## Data minimization

The detector reads only Phase 3 timeline projection columns: source timeline entry ID for internal evidence, client instance ID for sequence partitioning, event name, registered semantic page/tab/panel IDs, effective event time, client sequence, chronology status, gap flag and entry status.

It does not read raw metadata, page paths, URLs, query strings, DOM text, labels, search terms, typed values, form contents, clipboard data, filenames, exports, credentials, cookies, tokens, stock symbols, shareholder names or investor IDs.

The persisted pattern contains only registered semantic IDs. Pattern hashes contain only canonical semantic states and normalization version.

## Consent and deletion

- Phase 3 creates the loop job only after timeline materialization.
- The worker checks current consent when loading and rechecks under row lock before materializing.
- Loop jobs and detections cascade from Analytics sessions.
- Occurrence evidence cascades from source timeline entries.
- Phase 3 consent withdrawal removes source events, sessions, checkpoints and reconstruction jobs; the Phase 4 dependent rows cascade.
- Retention purge immediately deletes loop detections for affected sessions and marks the loop job `source_timeline_invalidated` until Phase 3 rebuilds the timeline.
- A deleted session cannot be recreated by a loop worker because its job FK is removed with the session.

## Authorization

All three retrieval routes use the existing server-verified `current_user` principal and constrain queries by the principal's user ID. Session and loop IDOR attempts return 404. No admin individual inspection route is added.

## Chronology and inference limits

A repeated path is an observed sequence only. It is not evidence of frustration, confusion, dissatisfaction, mental health, personality, financial capability or sensitive characteristics. Only explicit `tab_change` observations with trusted per-instance chronology can be confirmed. Other navigation states remain ambiguous.

## Audit and privileged access

Phase 4 adds no new privileged admin route. Existing Phase 3 audit/MFA rules remain the only path for admin timeline inspection. Individual loop API responses are self-only.

## Residual security gates

The API/worker integration still requires the full database IDOR, consent-withdrawal race, deletion/retry, lease-expiry and concurrent-worker test matrix. Production worker supervision, monitoring and independent security review remain unverified. No production data was accessed or changed.
