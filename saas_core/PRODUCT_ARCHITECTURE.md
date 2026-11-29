# Tloomberg product architecture — microservice ownership

## 1. Canonical ownership

Every business capability has one authoritative service and one authoritative
database. The SaaS API composes account experiences; it does not duplicate the
domain logic or records owned by another service.

| Domain | Source of truth | SaaS API relationship |
|---|---|---|
| Authentication, sessions, roles, permissions, MFA and legal acceptance | Identity Service / Identity PostgreSQL | Validates sessions and consumes claims through private HTTP |
| Account preferences and non-secret user projection | SaaS API / SaaS PostgreSQL | Owns these records |
| Plans, orders, payment reconciliation, refunds, subscriptions, entitlements, wallet and referrals | Commerce Service / Commerce PostgreSQL | Calls private Commerce contracts; no local entitlement fallback |
| CRM directory, customer lifecycle, interactions and follow-ups | CRM Service / CRM PostgreSQL | Routes requests to CRM; no local CRM writer |
| Support tickets, conversations, internal notes and FAQ | CRM Service / CRM PostgreSQL | Routes requests to CRM; no second Support service/database |
| Consent, browser event ingestion, analytics reports and retention | Analytics Service / Analytics PostgreSQL | Loads the SDK only after the Analytics endpoint and privacy controls are enabled |
| Market instruments, prices, shareholders, ownership and portfolios | Existing market-service family | Reads authorized data through the market APIs |

Identity UUIDs are stable cross-service identifiers, not cross-database foreign
keys. No service queries another service's database.

## 2. Identity and account experience

Identity is the authority for credentials, sessions, user status, roles,
permissions, MFA and legal-acceptance evidence. Production browser
authentication is routed to Identity. SaaS validates the opaque session through
Identity's private introspection API and may retain a non-secret projection
(username, display name, verification state and stable UUID) for account
composition.

SaaS owns account preferences such as theme, Jalali/Gregorian calendar,
Rial/Toman display currency and locale. Profile changes that affect Identity
facts are sent to Identity and the resulting safe projection is synchronized
back to SaaS. A local SaaS projection is not an independent identity authority.

## 3. Plans, subscriptions and feature access

Commerce is the sole source of truth for plans, prices, payment orders,
provider attempts/events, subscription status and paid feature entitlements.
The account API reads subscription history and entitlements through
Commerce's private service contract. Missing or unavailable Commerce causes a
fail-closed response; the SaaS database's historical `plans` and
`subscriptions` tables are never used as a live fallback.

The current commercial catalogue includes the monthly and quarterly premium
plans. Provider payment remains disabled until official merchant credentials,
signed callback verification, reconciliation and sandbox tests are available.
A browser redirect must never activate a subscription.

## 4. Wallet and referral accounting

Wallet is owned exclusively by Commerce. Its append-only integer-Toman ledger
contains separate cash and gift buckets; available withdrawal is based on
cash after active reservations, and gift is never withdrawable. Eligible
purchases consume gift before available cash. Ledger entries are idempotent and
accounting signs/buckets are validated before persistence. Checkout settlement,
ledger debits, allocation, order state and subscription activation are
transactional within Commerce.

Referral attachment and reward issuance also belong to Commerce. A reward is
issued only after verified qualification and settlement, as one idempotent gift
credit. SaaS registration never inserts into a wallet table and the SaaS
runtime role cannot mutate historical wallet or financial tables.

Implementation details and API contracts: `docs/saas/PHASE_4_PAYMENTS.md`
and `docs/saas/PHASE_5_WALLET_REFERRALS.md`.

## 5. CRM and Support

CRM is one independent service and one database owner. It owns customer
projections, lifecycle, interactions, follow-ups and CRM audit history.
Support is a capability inside CRM—not a second microservice and not a feature
inside `saas_core`. CRM owns tickets, messages, staff-only internal notes and
FAQ.

Identity remains the authority for staff roles and permissions. CRM validates
sessions and staff permissions through private Identity contracts. CRM writes
its own customer projection and ticket data to CRM PostgreSQL; internal notes
are never returned to customer views or sent to product Analytics.

Implementation details: `docs/saas/PHASE_6_SUPPORT.md` and
`docs/saas/PHASE_10_CRM.md`.

## 6. Product Analytics and privacy

Analytics is an independent service with a dedicated database. It owns
versioned consent, event ingestion, deduplication, rate limits, reports,
retention and analytics audit. Consent defaults off. Only authenticated,
currently opted-in sessions can submit allow-listed event batches. The event
contract excludes passwords, OTPs, form values, typed text, bank/payment data,
private Support content, IP addresses and user-agent strings.

Analytics outages do not cause the SaaS API to read old event tables. Revoking
consent stops further collection and deletes identifiable raw events while
preserving append-only consent evidence. The browser SDK remains disabled
until the API, session topology, privacy notice and retention controls have
been reviewed and deployed.

Implementation details: `docs/saas/PHASE_7_PRODUCT_ANALYTICS.md`.

## 7. Public API routing

The same-origin Edge routes each capability to exactly one service:

| Public path | Upstream |
|---|---|
| `/api/v1/auth/*` | Identity |
| `/api/v1/payments/*`, `/api/v1/plans`, `/api/v1/subscriptions`, `/api/v1/wallet/*` | Commerce |
| `/api/v1/crm/*`, `/api/v1/support/*` | CRM |
| `/api/v1/analytics/*` | Analytics |
| Account/profile/preferences and SaaS-only admin/backup APIs | SaaS |

Private service-to-service endpoints are not exposed by the Edge. Every
write remains protected by the owning service's session, permission, MFA,
CSRF and audit controls.

## 8. Migration and historical data

The former SaaS schema still contains legacy payment, subscription, wallet,
CRM, Support and Analytics tables. They are preserved as historical source
data only; their existence does not make SaaS the current owner.

The runtime SaaS database role is denied INSERT, UPDATE, DELETE and TRUNCATE
on those legacy service-owned tables. Read-only importers use a separate
migration-owner connection and copy data to the dedicated Commerce, CRM or
Analytics database. Each importer is dry-run first, verifies the expected
database names and source/target parity, and never deletes historical source
rows.

A production cutover is not complete merely because code and tests pass. It
requires reviewed dry-run inventories, verified imports, financial parity,
backups and restore rehearsal, a maintenance window, rollback plan, monitoring
and an explicit operator sign-off before legacy source data can ever be
archived or removed.

## 9. Boundary invariants

- Wallet, payments, subscriptions and entitlements: Commerce only.
- CRM directory, Support tickets/messages and FAQ: CRM only.
- Product Analytics consent, events and reports: Analytics only.
- Credentials, session validity, roles and permissions: Identity only.
- Account preferences and SaaS composition: SaaS only.
- Market data remains outside SaaS and is accessed through its established
  market-service family.
