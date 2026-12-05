# Phase 0 — Repository Architecture Audit

Audited repository: ITMAhDIK/tsetmc_site
Ref: database-optimizer
Commit: 0ac5eda9ae46b17af239ad4466692a1516779729
Tree: 964eb36eaffca7daae7df054c6a1d2d13c33ed27
Tree size: 411 paths. Scope is read-only audit; no runtime code, schema, migration or production setting was changed.

## Existing components

| Path | Observed responsibility |
|---|---|
| analytics_service/api.py | FastAPI routes, Pydantic request models, body-size middleware, authorization, health/readiness |
| analytics_service/service.py | Consent, event validation/ingestion, aggregate reports, user history, retention |
| analytics_service/db.py | Dedicated Analytics PostgreSQL pool and production configuration checks |
| analytics_service/identity.py | Private Identity introspection adapter; no direct Identity DB access |
| analytics_service/retention_worker.py | Scheduled retention purge with advisory transaction lock |
| analytics_service/schema/001_analytics_core.sql | Dedicated consent, events, rate limit and audit schema |
| identity_service/api.py | Identity auth, private service authentication and introspection |
| identity_service/schema/001_identity_core.sql | Users, credentials, sessions, RBAC, MFA, legal acceptance, outbox and audit |
| docs/analytics.js | Browser SDK with explicit consent and six event types |
| docs/analytics-config.js | Public SDK config; apiBase deliberately empty |
| Dockerfile.analytics | Non-root Analytics image and health check |
| docker-compose.saas.yml | Local multi-service stack with distinct DB services |
| scripts/manage_analytics_migrations.py | Ordered checksum-protected migration runner |
| docs/architecture/USER_JOURNEY_INTELLIGENCE.md | Chronological journey target plan |
| docs/architecture/PHASE_7_PRODUCT_ANALYTICS.md | Earlier extraction record; branch label is historical, not provenance for this audit |
| saas_core/analytics/* | Legacy Analytics implementation retained in SaaS source |
| saas_core/schema/005, 008, 009 analytics migrations | Historical SaaS-side schema evolution |
| tests/analytics_service/* | Analytics unit and PostgreSQL integration tests |
| tests/pages/analytics.test.cjs | Browser SDK tests |
| tests/architecture/test_analytics_microservice.py | Deployment/data-boundary assertions |

The tree also contains Identity, Commerce, CRM, Notification, Market Data, Ownership, Portfolio and Screener domains. This is a multi-domain repository, not a standalone Analytics repository.

## Current API

Service paths: GET /health, GET /ready, GET /analytics/consent, PUT /analytics/consent, POST /analytics/events, GET /analytics/admin/overview, /pages, /heatmap, /funnel, /retention, /paths, GET /analytics/admin/users/{user_id}/events, GET /analytics/admin/users/{user_id}/paths, DELETE /analytics/admin/retention/expired. The documented public edge prefix is /api/v1/analytics; Caddy strips /api/v1 before proxying.

## Current data model

Dedicated Analytics schema contains analytics_consents, append-only analytics_consent_history, analytics_events, analytics_ingestion_limits and analytics_audit_logs. The migration runner manages analytics_schema_migrations. Events include user_id, optional anonymous_id, Identity session_id, event_name, page_path, component_id, element_role, occurred_at, received_at, viewport and scroll/activity measurements, JSONB metadata, client_event_id, click coordinates and event_order. A DB sequence creates event_order.

Identity schema contains users, auth_identities, email_verifications, phone_verifications, sessions, roles, permissions, role_permissions, user_roles, user_admin_mfa, legal_acceptances, notification_outbox and admin_audit_logs. There are no cross-database foreign keys.

## Browser behavior

The SDK requires explicit opt-in and server consent, sends allow-listed fields, tracks page/navigation/feature/click/scroll/active-time events, bounds queue/batch sizes, flushes on interval/visibility/pagehide and avoids reading textContent, href, form values or query strings. It discards local pending events on withdrawal. The public apiBase is empty. It has no client occurrence timestamp, client sequence, per-tab instance ID, explicit tab/panel model or interaction correlation.

## Security and operations

Analytics introspects Identity through private POST /internal/introspect using a service token and the user's opaque session token. Identity remains authoritative for user/session/roles/permissions. Production config checks dedicated DB, TLS verify-full, private Identity config, trusted hosts and HTTPS origins. Body cap is 64 KiB; batch is 1–50; default rate limit is 600 events/user/minute. User-level access requires analytics.users.read, superadmin and MFA within 15 minutes; individual reads are audited. Aggregate suppression threshold is five. These are code observations, not a penetration test or production certification.

## Tests and CI inventory

- tests/analytics_service/test_unit.py: event allowlist, path normalization, privacy minimization, API routes, Identity adapter, production config, MFA, TLS, body size and retention settings.
- tests/analytics_service/test_postgres_integration.py: consent, ingestion, idempotency, audit, erasure, cohort suppression, paths, import, consent rotation, retention, rate limit and equal-timestamp ordering.
- tests/architecture/test_analytics_microservice.py: service boundary, edge routing, non-root image, schema isolation and disabled SDK.
- tests/pages/analytics.test.cjs: SDK behavior.
- tests/saas/test_analytics_paths.py and tests/saas/test_product_analytics_phase7.py: legacy compatibility behavior.
- python-tests workflow provisions separate disposable Analytics and Identity DBs and runs Analytics tests; security workflow includes pip-audit, Bandit, shell syntax, compile and image checks.

Workflow definitions are evidence of intended CI, not evidence that a CI run was executed for this audit.

## Gaps against journey target

Missing client occurrence time and skew classification; per-instance sequence; browser instance identity; separate behavioral session builder; first-class navigation/tab/panel and interaction IDs; per-container scroll identity; strict versioned event/metadata schemas; durable worker queue and checkpoints; derived feature store; bounded cursor-paginated timeline API; deletion propagation to future derived data; operational metrics/alerts; unified feature-flag governance.

## Risks and contradictions

1. Current occurred_at is assigned with server now() at ingestion. It is not browser occurrence time.
2. event_order is insertion order and cannot prove chronology of delayed client events.
3. Current session_id is sourced from Identity principal; it is an authentication session, not a behavioral session.
4. user_id UUID is linkable pseudonymous data, not anonymous data.
5. Current idempotency unique key is (user_id, client_event_id); same key with changed payload is not explicitly surfaced as conflict.
6. Consent withdrawal deletes raw events and rate-limit state; future derived stores need deletion propagation and anti-resurrection tombstones.
7. Historical SaaS analytics migrations coexist with the dedicated Analytics schema; the dedicated migration runner must own the Analytics DB.
8. Phase 7 documentation names a different branch. This audit is pinned to the current branch commit and does not infer files from another branch.
9. Compose/CI definitions do not prove production DBs, secrets, routes or SDK activation are live.

## Conclusion

The repository already has a meaningful consent-aware Analytics service. Phase 1 should extend it compatibly, not create a parallel system. Production readiness and chronological journey reconstruction are not certified by this audit.
