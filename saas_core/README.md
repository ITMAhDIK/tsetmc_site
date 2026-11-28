# Tloomberg SaaS API — Account Composition Layer

The `saas_core` package is the account-composition and SaaS administration API.
It is not a monolithic home for billing, wallet, customer support, CRM or product
analytics. Those capabilities remain independently deployed microservices.

## Canonical service ownership

| Capability | Authoritative owner | Database |
|---|---|---|
| Credentials, sessions, roles, permissions, MFA and legal acceptance | Identity Service | Identity PostgreSQL |
| Non-secret user projection, account preferences, account BFF, SaaS-specific administration and backups | SaaS API | SaaS PostgreSQL |
| Plans, orders, payment attempts/events/reconciliation notes, refunds, subscriptions, entitlements, wallet ledger, withdrawals and referrals | Commerce Service | Commerce PostgreSQL |
| Customer projection, lifecycle, interactions, follow-ups, support tickets, conversations, internal notes and FAQ | CRM Service | CRM PostgreSQL |
| Analytics consent, event ingestion, reports, retention and analytics audit | Analytics Service | Analytics PostgreSQL |
| Instruments, prices, ownership, investor portfolios and market queries | Market service family | Market databases and read-only projections |

Each service owns its schema and migrations. No cross-service SQL joins, shared
tables or foreign keys are allowed. Cross-service identity is carried as an
opaque, stable Identity UUID through private HTTP contracts.

## What SaaS owns

- Account composition and the non-secret user projection needed by the account UI.
- Account preferences: theme, calendar, currency and locale.
- The SaaS dashboard BFF, combining user aggregates from Identity with financial
  aggregates from Commerce over separate private contracts.
- SaaS-specific administrator and backup workflows. Identity remains the
  authoritative source for credential, session, role and permission decisions.
- Same-origin routing and the public account API boundary.

SaaS does **not** create wallet accounts, write payment or subscription records,
decide paid entitlements from local tables, store support tickets, own CRM
interactions or ingest product analytics events.

## Service integration

The public Edge in `Caddyfile.saas` routes the service-owned prefixes:

- `/api/v1/auth/*` to Identity.
- `/api/v1/payments/*`, `/api/v1/plans`, `/api/v1/subscriptions` and
  `/api/v1/wallet/*` to Commerce.
- `/api/v1/crm/*` and `/api/v1/support/*` to CRM.
- `/api/v1/analytics/*` to Analytics.
- Remaining account/profile/preferences and SaaS-only administration paths
  are handled by the SaaS API.

The SaaS account API fetches subscription history and paid entitlements from
Commerce only. If Commerce is unconfigured or unavailable, the account API
fails closed; it does not fall back to the historical SaaS subscriptions table.
Registration creates only the SaaS-side account projection/preferences and
legal evidence; it never creates a Commerce wallet row. Commerce initializes
wallet state as part of its own lifecycle.

## Historical schema and controlled migration

Files under `saas_core/schema` include historical definitions for the former
monolithic implementation. Tables for Commerce, CRM, Support and Analytics are
retained only as a migration source until a separately approved cutover is
verified. They are not active SaaS data stores.

The SaaS migration runner grants the runtime role write privileges only on
SaaS-owned tables. Legacy service-owned tables receive SELECT-only access and
are denied INSERT/UPDATE/DELETE/TRUNCATE. Their importers use a dedicated
read-only source connection and write into the owning service database.

Use dry-run first and reconcile source/target counts before any apply:

- Commerce: `scripts/migrate_saas_commerce.py`
- CRM customer history: `scripts/migrate_legacy_crm.py`
- Support tickets/messages/FAQ: `scripts/migrate_legacy_support.py`
- Analytics consent/events: `scripts/migrate_legacy_analytics.py`

Do not drop or truncate historical source rows automatically. Retain them until
backups, row-level parity, financial totals, operational cutover and rollback
readiness have been independently verified.

## Development and validation

Run SaaS migrations with `scripts/manage_saas_migrations.py` against the
dedicated SaaS PostgreSQL database. The production Compose migration job also
receives the pre-created low-privilege runtime role and applies the table-level
ownership grants.

Independent service checks live with each service:

- Commerce: `tests/commerce`
- CRM and Support: `tests/crm_service`
- Analytics: `tests/analytics_service`
- Cross-service ownership contracts: `tests/architecture`

A green unit-test suite is necessary but not sufficient for production cutover.
Separate production databases, secrets, provider credentials, reviewed data
imports, backup/restore, load/soak, monitoring and privacy/security review remain
release gates.
