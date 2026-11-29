# Tloomberg — Microservice Architecture

## Canonical service ownership

The platform is a microservice system. Each business capability has one
authoritative service and one database owner. SaaS is not a home for duplicate
business logic; it is the account-composition and account-administration API.

| Capability | Owner | Persistence |
|---|---|---|
| Credentials, sessions, roles, permissions, MFA, legal acceptance | Identity Service | Identity PostgreSQL |
| User profile projection, preferences, account API, SaaS admin users/roles/backups | SaaS API | SaaS PostgreSQL |
| Plans, payment orders/attempts/events, subscriptions, wallet ledger, withdrawals, referrals, financial administration | Commerce Service | Commerce PostgreSQL |
| Customer directory, lifecycle, interactions, follow-ups, support tickets, conversations, internal notes and FAQ | CRM Service | CRM PostgreSQL |
| Event consent, browser event ingestion, analytics reports, retention and analytics audit | Analytics Service | Analytics PostgreSQL |
| Instruments, prices, shareholder/ownership, portfolios and market queries | Market service family | Existing market SQLite and read-only Sidecar projections |

No cross-service database connections, joins or foreign keys are allowed.
Stable Identity UUIDs are carried over private HTTP contracts and stored as
opaque identifiers in other service databases. Each service uses its own
runtime credentials, migration credentials, migration history, health checks,
Docker image and readiness endpoint.

## Identity and service-to-service contracts

Identity is the authoritative owner of user identity, credentials, sessions,
role/permission claims, MFA and legal-acceptance evidence. Other services
validate browser sessions through Identity's private introspection contract;
an Identity outage fails closed. Service-to-service calls use distinct,
high-entropy tokens and expose only the minimum data required:

- CRM receives the active user UUID and minimal display/verification fields
  during authenticated requests. CRM stores its own customer projection.
  Staff-assignee eligibility is checked through an Identity role contract.
- Commerce receives the minimal status/verified-phone projection needed for
  purchases and financial workflows. Financial admin wallet access can resolve
  an account projection from Identity without requiring a prior Commerce
  purchase.
- Analytics receives the user/session/role/permission/MFA claims needed for
  consent-gated event ingestion and privileged reporting.

No password hash, session token, OTP, bank account detail or raw credential is
projected into another service.

## API routing

The same-origin Edge in `Caddyfile.saas` is the public API router:

- `/api/v1/auth/*` → Identity
- `/api/v1/analytics/*` → Analytics
- `/api/v1/payments/*`, `/api/v1/plans`, `/api/v1/subscriptions`,
  `/api/v1/wallet/*` → Commerce
- Commerce-owned financial admin paths under `/api/v1/admin/*` →
  Commerce (plans, subscriptions, payment reconciliation, wallet, withdrawals,
  referrals and Commerce audit logs)
- `/api/v1/admin/dashboard` → SaaS. The SaaS dashboard BFF combines user KPIs
  from Identity's private `GET /internal/users/summary` contract with financial
  KPIs from Commerce's private `GET /internal/admin/summary` contract. It does
  not query or join either service database
- `/api/v1/crm/*` and `/api/v1/support/*` → CRM
- Remaining account/profile and SaaS user/role/backup admin APIs → SaaS

Private service endpoints are not exposed through the Edge. Caddy strips
`/api/v1` before forwarding to service apps. Cookie-based writes require
same-origin/allowed-origin CSRF proof at the relevant API boundary.

## Commerce and Wallet

Commerce owns plan pricing, orders, payment attempts/events, refunds,
subscriptions, wallet cash/gift ledger, wallet checkout allocations,
withdrawal reservations and referral rewards. Wallet ledger entries are
append-only and idempotent. Positive/negative amount signs and allowed buckets
are validated by entry type. Gift is spent before unreserved cash; gift is
non-withdrawable and cash reserved for withdrawal cannot be spent.

Wallet payment, ledger debits, allocation, order settlement, subscription
activation and eligible referral reward commit atomically. Gateway callback
settlement requires server verification and exact event replay matching.
SnapPay/DigiPay adapters remain fail-closed until official merchant contracts
and sandbox credentials are provisioned. Bank onboarding/verification and
payout execution remain unavailable until approved integrations exist.

Commerce owns all Super Admin financial APIs and the append-only financial
audit log. SaaS does not use Commerce tables as live application state and does not
write to them. The only access to former Commerce rows is through the explicit,
read-only cutover importer; the SaaS runtime role has SELECT-only access to
those legacy source tables. The dashboard reads current aggregates through
Commerce's private API. SaaS retains only account/user/role/backup operations
and the dashboard composition endpoint.
The BFF fetches user aggregates from Identity and financial aggregates from
Commerce over separate private service-token contracts; it does not store or
recalculate those service-owned metrics.
SaaS can manage Identity-owned account roles/status through Identity's private
contract.

## CRM and Support

CRM owns the customer projection, lifecycle stage, staff assignment,
append-only interaction history, follow-ups, ticket queue, ticket messages,
private internal notes, FAQ and audit records. A per-user daily ticket quota
uses a PostgreSQL advisory transaction lock. Ticket plus initial message are
created atomically. Customer-facing SQL explicitly excludes internal notes.
Staff queue, assignment, status, replies and internal notes require Identity
permissions plus recent MFA; assignment eligibility is checked against
Identity roles, not a local copied role table.

Legacy SaaS CRM data and Support tickets/messages/FAQs are imported by
explicit dry-run-first tools. The source database is read-only; user, record
and ticket IDs, ticket numbers and timestamps are preserved and target parity
is verified. Run the CRM customer/interaction importer before the Support
importer so staff queues can join against the CRM customer projection. Source
records are not deleted during migration.

## Analytics and privacy

Analytics is an independent FastAPI service and dedicated database. Consent
defaults off and is versioned. Event batches are authenticated, rate-limited,
bounded and allow-listed. Page paths are minimized; query strings/fragments
and free-form text are rejected. A client event UUID binds to a single
immutable event payload: exact retries are idempotent and changed payloads
are rejected. Revoking consent deletes identifiable raw events and rate-limit
state while preserving immutable consent evidence.

Aggregate reporting includes overview, top pages, click heatmaps, ordered
funnels, mature D7/D30 retention and in-session journey analysis. Cohorts
below five users are suppressed. User-level inspection and retention
maintenance require dedicated superadmin permission, recent MFA and audit
records. The browser SDK remains disabled until the production API, session
cookie topology and approved privacy notice are live.

## Database migration and rollback

Legacy SaaS schema migrations are retained as historical source definitions.
No live SaaS tables are dropped automatically. Commerce, CRM, Support and
Analytics importers require explicit `--dry-run` or `--apply`, verify
expected source and target database names, use a read-only source snapshot,
preserve source data and verify target parity. Apply only after backups, dry-run reconciliation
and a controlled maintenance window. Service migration runners enforce
checksums, advisory locks and expected database identity.

## Tests and release gates

The repository has independent Commerce, CRM, Analytics and Identity test
suites. CI provisions a disposable PostgreSQL database for each service,
applies and checks migrations, then runs API, persistence and cross-service
contracts. Market data remains mounted read-only and is exercised alongside
the SaaS services in architecture tests.

Passing CI does not by itself mean production readiness. Live provider
integrations, production secrets, database provisioning, dry-run-reviewed
data migration, backup/restore rehearsals, load/soak and failure testing,
network restrictions, monitoring/on-call and independent security/privacy
review remain release gates. No live financial provider or production
database cutover is claimed by this branch.
