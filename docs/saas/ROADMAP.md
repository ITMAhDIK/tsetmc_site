# Tloomberg Delivery Roadmap

## Architecture rule

The platform remains a microservice architecture. Each business capability has
one authoritative owner and one database. Historical SaaS product phases are
implementation history, not permission to keep duplicate runtime modules.

| Capability | Canonical owner | Boundary |
|---|---|---|
| Credentials, sessions, roles, permissions and MFA | Identity | Identity PostgreSQL |
| Account/profile composition and SaaS user/role/backup admin | SaaS | SaaS PostgreSQL |
| Plans, payments, subscriptions, Wallet, referrals and financial admin | Commerce | Commerce PostgreSQL |
| Customer directory, interactions, follow-ups, Support tickets, internal notes and FAQ | CRM | CRM PostgreSQL |
| Consent, event ingestion, reporting and retention | Analytics | Analytics PostgreSQL |
| Instruments, prices, ownership, portfolios and screening | Market service family | Market SQLite and read-only projections |

No cross-service database joins or foreign keys are permitted. Stable user
UUIDs are carried through private Identity HTTP contracts. Caddy routes each
public API prefix to its owning service; SaaS is not a shared business-data
database or runtime host for other service routers.

## Phase 5 — Wallet and referrals (Commerce)

Commerce is the sole runtime owner of the cash/gift ledger, wallet checkout,
withdrawal reservations, referral attribution and rewards. Ledger amounts,
entry types and buckets are checked together; entries are append-only and
idempotent. Gift is spent before unreserved cash and is never withdrawable.
Wallet checkout, payment allocation and subscription activation are atomic.
Commerce Super Admin owns financial operations and their audit records.

Live top-ups, bank-account onboarding/verification and payout execution remain
disabled until official merchant/bank integration contracts and sandbox
credentials exist. Referral reward amount needs a versioned business setting.

## Phase 6 — CRM and Support (CRM)

CRM exclusively owns customer projections, lifecycle, staff assignment,
interactions, follow-ups, Support tickets, customer conversations, internal
notes and FAQ. CRM projects minimal Identity user fields using private session
introspection; staff assignment eligibility is checked against Identity roles.
It has no Identity/SaaS database connection or cross-service foreign keys.

Caddy routes both `/crm/*` and `/support/*` to CRM. The support migration is
dry-run-first, reads SaaS source rows read-only, preserves ticket/message/FAQ
IDs and ticket numbers, verifies copied rows and never deletes source data.
Attachments, notifications, SLA timers, staff/customer UI and advanced abuse
controls remain future work.

## Phase 7 — Product Analytics (Analytics)

Analytics exclusively owns versioned opt-in consent, event ingestion, event
retention, analytics audit and reports. Consent defaults off. Event batches
are bounded and allow-listed. Each client event UUID binds to one immutable
payload: exact retries are idempotent; conflicting replays are rejected.
Reports provide overview, top pages, click heatmaps, ordered funnels, mature
D7/D30 retention and same-session journeys. Small aggregate cohorts are
suppressed, and user-level inspection requires superadmin permission, recent
MFA and audit.

The legacy Analytics importer is dry-run-first and read-only on the source.
The browser SDK remains disabled until production session/API/privacy
prerequisites are reviewed. Admin analytics dashboard UI and high-volume
load/soak work remain.

## Phase 8 — SaaS Super Admin

SaaS owns user/role/account operations, SaaS-specific summaries, backups and
SaaS audit. Commerce owns plan, subscription, payment reconciliation, wallet,
withdrawal and referral administration. CRM owns support queues and FAQ
administration. Analytics owns analytics reporting and privacy controls.
Caddy routes these paths to the corresponding service.

## Migration and production gates

Legacy SaaS schema migrations and tables are retained as historical source
data. No source tables are dropped by this branch. Importers require an
explicit dry run, database-name checks, backups, parity review and a
controlled maintenance window before `--apply`; source databases remain
read-only during import.

CI provisions separate disposable PostgreSQL databases for Identity,
Commerce, CRM and Analytics, applies checksummed migrations and runs service
and cross-service tests. Passing CI is necessary, not sufficient, for
production. Official payment-provider sandbox integration, bank verification
and payouts, production secrets/database provisioning, reviewed data cutover,
backup/restore and off-host retention drills, load/soak and failure testing,
network restrictions/WAF, monitoring/on-call, independent security/privacy
review and jurisdiction-specific legal review remain release gates. No live
provider, production database migration or production cutover is claimed.
