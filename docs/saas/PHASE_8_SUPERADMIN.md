# Phase 8 — Super Admin Console

## Canonical service ownership

The Super Admin experience is a service-composed BFF, not a second copy of each domain:

- **Identity Service** is the source of truth for account directory/search/detail, credentials, sessions, MFA enrollment and verification, account status, roles, permissions, identity audit events and user lifecycle.
- **SaaS API** owns the Super Admin page/BFF, SaaS-only operational audit and backup orchestration. It forwards identity actions to Identity and must not write Identity or Commerce tables.
- **Commerce Service** owns plans, subscriptions, payment orders/reconciliation, wallet inspection and adjustment, withdrawals, referrals, financial metrics and financial audit history.
- **CRM Service** owns customer operations, Support tickets, internal notes and FAQ management.
- **Analytics Service** owns consent, product reports, user-level analytics inspection and analytics privacy/audit controls.

Caddy preserves the browser-facing route family and forwards each bounded route group to its owner. SaaS does not query or mutate Commerce, CRM or Analytics tables. Identity owns all role, account-status and MFA state.

## SaaS account administration

- Dashboard composes authoritative user KPIs from Identity with financial aggregates from Commerce. If either owner is unavailable, it returns 503 rather than showing partial or stale data.
- User search and detail are read through Identity's authenticated private admin contracts. Search results are paginated and omit email/password credential fields; full detail requires the same privileged permission.
- Account suspension/reactivation and role changes are written only by Identity. Only explicitly manageable roles (currently admin and support) may be granted or revoked through this UI; superadmin is not grantable from the role catalogue.
- Every private admin operation requires the Identity service credential, a valid acting-user session, superadmin-console access, the endpoint-specific permission and a recent session-bound MFA proof.
- MFA status, enrollment, confirmation and verification are proxied through the SaaS BFF to Identity. Secret encryption, replay protection, session verification and MFA persistence remain entirely within Identity.
- SaaS-only audit history and encrypted backup catalog/requests remain in SaaS. Historical Identity-owned tables in the old SaaS schema are read-only for migration/inspection and are not runtime sources of truth.

## Commerce financial operations

- Financial dashboard composes Identity user totals with Commerce subscriptions, payment orders, paid order totals, withdrawals and referral queue aggregates.
- Plan listing and audited updates; price/term changes affect new orders only.
- Subscription listing/cancellation, order listing and append-only payment reconciliation notes.
- Per-user wallet inspection and idempotent, audited cash/gift adjustments. Adjustments cannot make a bucket negative or consume cash reserved for an active withdrawal.
- Withdrawal approval/rejection and referral/reward visibility.
- Commerce-only audit log for financial actions.

Commerce admin APIs require the acting Identity session to carry superadmin-console access, the action-specific permission and recent MFA proof. Wallet changes are append-only ledger entries. Reconciliation notes do not settle payments, and a withdrawal decision does not claim that a bank payout occurred.

## CI evidence and release gates

The test suite exercises the Identity directory, MFA boundary and audit flow against Identity's separate PostgreSQL test database; the SaaS BFF contract tests verify that browser-facing handlers call Identity rather than local Identity tables. Commerce and CRM/Support have their own service/PostgreSQL test suites. A green test run proves these code paths under the CI environment only; it does not establish that live SMS, payment or banking providers are connected.

SnapPay/DigiPay merchant adapters are explicitly unconfigured in commerce_service/payments/gateways.py. Bank payout, live refund settlement, two-person financial approval, provider credentials, real notifications, load testing and independent security review remain external release gates. The Production Compose stack also blocks startup until the time-bounded production evidence register is complete.
