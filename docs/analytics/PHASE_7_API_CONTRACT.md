# Phase 7 — Admin Dashboard API Contract

## Base path
The new read-only aggregate endpoints are mounted under `/analytics/admin/dashboard` in the independent Analytics service. The public same-origin deployment prefix remains the existing `/api/v1/analytics`.

## Endpoints
- `GET /analytics/admin/dashboard/overview?period=30d`
- `GET /analytics/admin/dashboard/engagement?period=30d`
- `GET /analytics/admin/dashboard/features?period=30d`
- `GET /analytics/admin/dashboard/navigation?period=30d`
- `GET /analytics/admin/dashboard/friction?period=30d`
- `GET /analytics/admin/dashboard/data-quality?period=30d`
- `GET /analytics/admin/dashboard/metadata?period=30d`

## Reporting periods
Only `7d`, `30d`, and `90d` UTC calendar-day presets are accepted. Custom dates and additional filters are not accepted in this release. Invalid periods return 422.

## Authorization
Every endpoint resolves the principal through the existing Analytics Identity adapter and requires:
- `analytics.read` permission;
- `admin` or `superadmin` Identity role;
- privileged MFA enabled;
- `mfa_verified_at` within the last 15 minutes (with at most two minutes of clock skew).

Authorization is enforced by the API, not the frontend.

## Privacy and query composition
- Behavioral aggregates require at least five distinct eligible users.
- Suppressed values, user counts and session counts are omitted below the threshold.
- Complementary suppression is applied when a single category/day is suppressed.
- A serialized query-window ledger in append-only `analytics_audit_logs` blocks a different overlapping reporting window for 24 hours. All dashboard sections for the same exact window are allowed.
- No user IDs, session IDs, raw events, individual timelines, event sequences or payloads are returned.
- Suppression is applied server-side and is not bypassable by frontend filters or exports (exports are not provided).

## Response metadata
Responses include, where applicable:
- `reporting_period`: preset, UTC start and exclusive end;
- `generated_at`;
- `data_as_of`;
- `latest_materialization_published_at`;
- `freshness_status`;
- `availability_status`;
- `coverage_status`;
- `suppression_status`;
- `feature_definition_version`;
- `source_generation`.

Metric objects use `availability_status` values such as `available`, `unavailable`, `no_data`, or `suppressed`, with a reason code when appropriate.

## Error responses
- 401: no valid Identity session.
- 403: missing permission/admin role or missing/expired recent MFA.
- 409: overlapping reporting window temporarily suppressed by the anti-differencing guard.
- 422: unsupported reporting period or invalid request.
- 503: Identity introspection unavailable (from the existing adapter).

## Data ownership
The endpoints read Analytics-owned Phase 6 materializations and existing Feature Store job state. They do not query Identity tables, join across databases, read raw event payloads, or create a second feature pipeline.
