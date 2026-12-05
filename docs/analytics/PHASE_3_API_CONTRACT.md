# Phase 3 — Timeline API Contract

## Authentication

All routes use the existing Identity introspection dependency. Self-service routes derive user_id exclusively from the verified principal. Session IDs are always queried with user_id. Individual administrator access reuses analytics.users.read, superadmin, enabled MFA and the existing 15-minute verification check; each read writes an Analytics audit row.

## Routes

- `GET /analytics/timeline?limit=...`: current user's Analytics session summaries.
- `GET /analytics/timeline/sessions/{analytics_session_id}?limit=...&after_position=...`: one session's materialized entries.
- `GET /analytics/admin/users/{user_id}/timeline?limit=...`: administrator's session summaries for one user.

Limits are bounded (1–100, default 50). Session entry pagination uses the stable materialized timeline_position. GET requests never invoke reconstruction.

## Response privacy

Responses contain fixed description codes, registered semantic IDs, event type, timestamps, chronology state, sequence-gap indicator, source event UUID and reconstruction version. They do not contain raw metadata, page_path, URLs, DOM text, typed/search text, private record values or raw payloads.
