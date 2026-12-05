# Phase 5 — API Contract

All endpoints are mounted under `/api/v1/analytics/friction` through the existing Analytics router and use the server-verified Identity principal. There is no arbitrary user ID parameter and no admin individual-behavior endpoint.

## Routes

- `GET /me`: current user's processing and finding summary.
- `GET /me/summary`: same bounded summary contract.
- `GET /me/signals`: paginated findings; optional implemented signal/classification filters; page size 1–100; keyset cursor fields must be supplied together.
- `GET /me/sessions/{session_id}`: one owned session's reconstruction status, friction job state and bounded findings. Foreign or absent sessions return 404.
- `GET /me/targets`: bounded per-target aggregate for the current user.

## Response privacy

Responses include semantic target ID, signal code, classification, severity, observed times, click/evidence counts, algorithm/policy versions and source generations. They do not expose raw event payloads, source event IDs, timeline entry IDs, search queries, page paths, URLs, typed values, metadata or other users' data.

## Errors

- 401 unauthenticated.
- 404 missing or not-owned session.
- 422 unsupported signal/classification or malformed pagination cursor.
- GET requests never start detection or mutate processing state.
