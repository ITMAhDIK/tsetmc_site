# Phase 7 — Security and Privacy Review

## Required controls
- Identity introspection remains the only source of principal, roles, permissions and MFA state.
- All dashboard endpoints require `analytics.read`, admin/superadmin role and recent privileged MFA (15 minutes).
- No frontend-only authorization.
- All behavioral aggregation is server-side and aggregate-only.
- Minimum cohort is five distinct users, not five sessions.
- Suppressed values do not include exact user/session counts.
- Complementary suppression protects a sole hidden category/day from simple subtraction.
- Overlapping reporting windows are globally blocked for 24 hours; no arbitrary filters or custom windows are accepted.
- All dashboard access and suppression attempts are recorded in append-only Analytics audit logs.
- Request IDs are bounded and allow-listed before audit persistence.

## Prohibited output
No user/session IDs, user histories, event sequences, raw event payloads, private URLs, query strings, cookies, tokens, credentials, form content or sensitive DOM text are returned.

## Accepted source limitations
- Phase 4 loop values remain unavailable.
- Phase 5 repeated-click evidence remains candidate-only.
- Active duration remains unavailable where producer data is missing.
- User-level rollups are lifetime scoped and are not represented as historical period metrics.

## Tests required
Unit and PostgreSQL integration tests cover permission/role/MFA policy, k=5 suppression, complementary suppression, non-overlapping query-window policy, aggregate-only output and audit logging. API-level security and end-to-end tests remain release acceptance requirements.
