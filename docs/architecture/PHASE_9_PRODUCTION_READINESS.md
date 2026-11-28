# Phase 9 — Production readiness and cross-platform verification

## Goal

Phase 9 verifies that the Market platform and the Tloomberg SaaS platform can be operated together without sharing domain ownership, credentials or databases, and defines the evidence required before any public Production release.

This phase does not collapse the platforms into two monolithic deployment units. It preserves their independently owned services and stores. A passing integration test is not an operational production certification.

## Runtime boundaries

### Market platform

- Market Data owns instrument metadata and market prices.
- Ownership owns shareholder data and ownership events.
- Portfolio owns portfolio reconstruction and valuation.
- Screener owns filters, ranking and export.
- The Market API or gateway composes responses; it does not become the owner of these domains.

### SaaS platform

- Identity owns users, credentials, sessions, MFA, roles, permissions and legal acceptance.
- Commerce owns plans, subscriptions, orders, payment state, refunds, wallet ledger, withdrawals, referrals and financial audit.
- CRM owns customer lifecycle, support tickets, messages, internal notes and FAQ.
- Analytics owns consent, event ingestion, retention and product reporting.
- Notification owns preferences, notification inbox, delivery attempts and notification audit.
- SaaS API owns the browser-facing BFF, account composition, SaaS-only preferences/audit and backup orchestration.

Every service has an independent database and migration/runtime credentials. The old SaaS schema may contain historical tables for cutover, but the SaaS runtime is read-only for Identity/Commerce/CRM/Analytics-owned legacy tables. The Market database is never a SaaS service database.

## Cross-service contracts and tests

The integration suite should verify, at minimum:

1. Identity session introspection and profile projection into the SaaS BFF, with no duplicated credentials/session/role/MFA writes.
2. Super Admin account search/detail/status/role/MFA/audit flows through Identity, with service-token authentication, acting-user session, action permission and recent MFA.
3. Financial dashboards and user wallet/plan/order/withdrawal/referral routes through Commerce; ledger mutations and audit history remain Commerce-owned.
4. Support/customer operations through CRM and event/consent/reporting through Analytics, without cross-database SQL.
5. Notification creation and delivery state through Notification; identity contact lookup remains a private contract.
6. Migration runners for each service apply independently and refuse wrong databases, unsafe DSNs or modified migration history.
7. Browser/Gateway routing sends each public route to its owning service and does not publish internal service ports.
8. A service outage or invalid response fails closed with bounded 503/401/403 responses rather than falling back to stale local tables.
9. Backup orchestration is SaaS-owned while each service's data/restore plan remains separately documented and verified.

These are code/CI assertions. Run the required workflows on the exact candidate SHA, including separate PostgreSQL service tests and full regression suite. Do not quote results from a different, stale Phase 8/9 PR head as proof of the current candidate.

## Production operating controls

Before production, each service requires an approved image digest, own production database, migration and least-privilege runtime role, protected secrets and rotation path, readiness checks, logs/metrics and a recovery plan. The edge needs public DNS, verified TLS, managed WAF/bot controls and origin lockdown. Each SaaS API now uses a Redis-backed distributed limiter with a separate ACL/key namespace and HMAC secret; readiness fails closed if its managed TLS Redis backend is unavailable.

The SaaS production Compose uses a mandatory release-evidence gate before any service migration. The 14-gate register separately covers DNS/TLS, hosting/firewall, database identities/roles, secrets, SMS, payment, bank payout, managed WAF/origin lockdown, Redis ACL/distributed limiter, independent penetration testing, monitoring/on-call, encrypted off-site backup/restore for every service database, real staging load/DR and privacy/legal review. Missing or expired evidence stops startup.

## Validation status

- Automated contract and PostgreSQL test code exists for the current service boundaries. The exact candidate is not validated until its current GitHub Actions runs complete green.
- A local Compose parse or container build does not prove successful production startup.
- A mocked provider, fake SMS sender, ephemeral database, local backup bucket or test-only webhook does not prove live provider or recovery readiness.
- The checked-in production release-evidence template starts with all gates blocked. It must not be promoted unchanged.

## Non-negotiable external gates

The production host, DNS and certificate, managed service databases and roles, live secret manager and rotation process, payment/SMS/bank sandbox and merchant approval, WAF and distributed limits, independent penetration test, monitoring receiver and accountable on-call owner, real backup/restore and RPO/RTO, representative staging load/soak/DR and legal/privacy approval all require environment-specific proof. They cannot be verified from this repository alone.

## Release rule

Keep Phase 9 Draft and do not deploy or merge it as production-ready until all required service CI is green on the exact candidate, the evidence register is complete and current, and a named release owner has approved the rollback and incident procedures.
