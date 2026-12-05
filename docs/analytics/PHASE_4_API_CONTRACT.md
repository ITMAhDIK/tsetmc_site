# Phase 4 — API Contract

All routes are authenticated through the existing Analytics Identity dependency. Individual results are always scoped by server-verified principal user ID. No client-supplied user ID is trusted.

## Routes

### `GET /api/v1/analytics/loops`

Returns the current user's loop detections, newest first.

- `limit`: 1–100, default 50.
- Keyset cursor: `after_created_at` and `after_loop_id` must be supplied together.
- Response includes canonical semantic pattern, occurrence count, objective metrics, chronology/classification and algorithm/source versions.
- No raw event payloads, source event IDs or internal timeline entry IDs are returned.

### `GET /api/v1/analytics/loops/sessions/{analytics_session_id}`

Returns bounded loop detections for one Analytics session owned by the current user, together with Phase 3 reconstruction status and Phase 4 job status/error/attempt count. A foreign or missing session returns 404.

### `GET /api/v1/analytics/loops/{loop_id}`

Returns one current-user-owned loop and up to 100 occurrence boundary timestamps. A foreign or missing loop returns 404. Supporting evidence remains internal timeline-entry references and is not exposed as private record identifiers.

## Processing states

A missing job is `not_scheduled`; queued/running/failed/completed are returned from the durable job table. GET requests never start expensive detection. A completed job with zero loop rows is distinguishable from pending/failed processing.

## Response classifications

`candidate`, `confirmed`, `ambiguous`, `incomplete` are emitted by the current detector. `insufficient_evidence` and `suppressed` are reserved schema values and are not currently emitted.

## Errors and bounds

- 401: unauthenticated.
- 404: resource not owned by current user or absent.
- 422: malformed/incomplete pagination cursor.
- Maximum page size: 100.
- Occurrence detail is capped at 100.
- Worker limit failures are exposed as processing error codes, not converted into empty results.

No admin endpoint or public GitHub Pages endpoint exposes individual loop records in Phase 4.
