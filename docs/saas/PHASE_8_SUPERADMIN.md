# Phase 8 — Super Admin Console

## Ownership

The Super Admin experience is split by service ownership:

- **SaaS** owns user search/detail, account status and Identity-backed role
  management, SaaS-specific audit views and encrypted SaaS backup operations.
- **Commerce** owns plans, subscriptions, payment orders/reconciliation,
  wallet inspection and adjustment, withdrawal review, referrals, financial
  dashboard metrics and Commerce financial audit logs.
- **CRM** owns Support ticket queues, internal notes and FAQ management.
- **Analytics** owns consent, product reports, user-level analytics inspection
  and its own privacy/audit controls.

The public browser keeps the same `/api/v1/admin/*` path family where useful,
but Caddy routes each bounded set of endpoints to the owning microservice.
SaaS does not query or mutate Commerce, CRM or Analytics tables.

## SaaS account operations

- Dashboard user KPIs, searchable/paginated users and account detail.
- User suspension/reactivation and Identity-backed role management.
- Superadmin MFA gates, out-of-band bootstrap and last-superadmin protections.
- Encrypted backup catalog, backup requests and migration-backup cleanup.
- SaaS audit-log filters.

## Commerce financial operations

- Financial dashboard combines aggregate user KPIs from Identity's private
  summary contract with payment/subscription/withdrawal/referral metrics read
  from Commerce PostgreSQL.
- Plan listing and audited updates; price/term changes affect new orders only.
- Subscription listing/cancellation, order listing and append-only payment
  reconciliation notes.
- Per-user wallet inspection and idempotent, audited cash/gift adjustments.
  Adjustments cannot make a bucket negative or consume cash reserved for an
  active withdrawal.
- Withdrawal approval/rejection and referral/reward visibility.
- Commerce-only audit log for financial actions.

Commerce admin APIs require the Identity superadmin-console permission, the
specific action permission and a recent privileged MFA proof. Wallet changes
are append-only ledger entries. Reconciliation notes do not settle payments,
and withdrawal decisions do not claim that a bank payout occurred.

## Not included / release gates

The browser admin UI is an operator interface, not a substitute for backend
authorization. Actual bank payout, provider-backed refunds, two-person
approval for large wallet adjustments, outbound notifications, bulk actions,
concurrency/load testing and independent security review remain release work.
SnapPay/DigiPay, bank verification and live payouts remain disabled until
official provider contracts, credentials and sandbox verification are complete.

CI provisions independent Identity and Commerce databases and tests the API,
PostgreSQL persistence, permissions, MFA, idempotency and audit records. No
live financial provider or production database cutover is claimed.
