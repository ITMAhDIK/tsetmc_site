# Phase 7 — Operational Guide

## Access requirements
The dashboard is served through the existing authenticated admin console. Analytics endpoints independently require:
- an active Identity principal;
- `analytics.read`;
- `admin` or `superadmin` role;
- enabled MFA verified within 15 minutes.

If authorization or recent MFA is missing, the endpoint returns 403 and records a minimal denial event in the Analytics audit log.

## Dashboard API
The admin console uses the same-origin `/api/v1/analytics/admin/dashboard/*` route family:
- `overview`
- `engagement`
- `features`
- `navigation`
- `friction`
- `data-quality`
- `metadata`

## Reporting periods and privacy guard
Only UTC calendar presets 7d, 30d and 90d are accepted. Custom date ranges and extra filters are not enabled.

A global 24-hour query-window ledger is stored in the append-only Analytics audit log. All dashboard sections for the same exact reporting window are allowed. A different overlapping reporting window is temporarily rejected with HTTP 409 to reduce differencing risk. This policy applies across admin accounts, not just one browser session.

Behavioral results require at least five distinct users. Small cohorts and complementary values are suppressed server-side. Do not attempt to infer suppressed values by changing reporting windows or combining dashboard panels.

## Accepted source limitations
- User-level Feature Store values are lifetime-scoped and are not date-filtered historical user metrics.
- Phase 4 loop measures remain unavailable.
- Phase 5 repeated-click evidence remains candidate-only.
- Active duration remains unavailable where reliable producer data is absent.
- No individual user/session drill-down or exports are provided.

## Data quality
Each dashboard section runs in its own transaction with transaction-local `work_mem=24MB` and `max_parallel_workers_per_gather=0`; both settings reset automatically when the request transaction ends. This bounds sort/hash memory and avoids multiplying PostgreSQL parallel-worker memory across the seven independently requested sections. The dashboard's operational panel reports aggregate session/user rollup job states and stale/invalidated materialization counts. It does not expose job IDs, user IDs, session IDs, payloads, secrets or database credentials.

## Production prerequisites
- Keep the Analytics-to-Identity service token and existing service network configuration managed by the current deployment process.
- Keep production Analytics and SaaS metrics tokens separate and stored as mode-0600 secret files as required by the existing monitoring deployment.
- Production Prometheus scrape and alert delivery remain separate operational verification tasks; CI configuration validation is not proof of live delivery.
