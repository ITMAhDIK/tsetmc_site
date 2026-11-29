# Phase 7 — Product Analytics Service

## Canonical owner

Product Analytics is an independent FastAPI microservice with its own
PostgreSQL database. The SaaS API does not mount a legacy Analytics router
in either development or production, and SaaS readiness does not require
Analytics tables.

- Application: `analytics_service.api:app`
- Database: `ANALYTICS_DATABASE_URL`
- Migration: `analytics_service/schema/001_analytics_core.sql`,
  applied by `scripts/manage_analytics_migrations.py`.
- Public same-origin prefix: `/api/v1/analytics/*`, routed by Caddy to
  `analytics-api`.

Identity owns user/session identity, roles, permissions and MFA. Analytics
uses only Identity's private introspection contract; it does not query
Identity, SaaS, Commerce, CRM or Market databases and does not create
cross-service foreign keys.

## Consent and ingestion

- Product analytics consent defaults off and is versioned. A policy-version
  change requires fresh opt-in.
- Only authenticated, currently opted-in sessions may submit events.
  Identity derives the user and session identifiers server-side.
- Batches contain 1–50 events; request bodies are capped at 64 KiB.
- Event names and properties are allow-listed. Paths are origin-relative,
  query/fragment-free and have dynamic identifiers normalized.
- No passwords, OTPs, form values, typed text, payment fields, bank data,
  IP addresses or user-agent strings are accepted.
- Per-user ingestion limits are serialized across workers in PostgreSQL.
- `client_event_id` is an idempotency key: exact duplicate payloads are
  counted as duplicates, but reusing the same ID with a different payload
  returns a validation error and stores no conflicting event.
- Revoking consent immediately stops collection and deletes that user's
  identifiable raw events and rate-limit state. `DELETE /analytics/me/data`
  provides authenticated self-service erasure, clears rate-limit state and
  withdraws consent in the same transaction. Append-only consent history and
  erasure audit evidence remain retained.

## Reporting and controls

Reports include overview KPIs, top pages, click heatmaps, ordered event
funnels, mature weekly D7/D30 retention cohorts and repeated page-view
journeys within one session. Aggregate cohorts below five distinct users are
suppressed. User-level event/path inspection requires superadmin role,
dedicated permission and MFA verified within the last 15 minutes; each
individual read is audited.

Raw-event retention is bounded to 30–730 days (365 by default). A dedicated
worker uses a PostgreSQL advisory lock and writes immutable purge audit
records. The browser SDK remains disabled until production API/session/privacy
prerequisites are provisioned and reviewed.

## API surface

- `GET /analytics/consent`, `PUT /analytics/consent`
- `POST /analytics/events`
- `DELETE /analytics/me/data` — erase the authenticated user's event data and withdraw consent
- `GET /analytics/admin/overview`, `pages`, `heatmap`, `funnel`,
  `retention`, `paths`
- `GET /analytics/admin/users/{user_id}/events`
- `GET /analytics/admin/users/{user_id}/paths`
- `DELETE /analytics/admin/retention/expired`
- `GET /health`, `GET /ready`

## Legacy data migration and validation

`scripts/migrate_legacy_analytics.py` is dry-run first, reads legacy SaaS
rows read-only, preserves event IDs/order, strips sensitive URL components and
free-form metadata, and does not delete source data. Run and reconcile its
inventory before any controlled cutover.

CI provisions a dedicated disposable Analytics database, applies checksummed
migrations, and runs Analytics unit, PostgreSQL, API, consent-revocation,
idempotency, RBAC, cohort-suppression and retention tests. Production
deployment, live-data migration, enabling SDK tracking, admin dashboard UI,
high-volume load/soak and independent privacy/security review remain separate
release gates.
