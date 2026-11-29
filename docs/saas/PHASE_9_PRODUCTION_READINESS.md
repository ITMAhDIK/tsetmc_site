# Phase 9 — Production readiness and release verification

## Release decision

**Status: BLOCKED — NOT READY FOR PUBLIC PRODUCTION.**

Phase 9 contains deployable configuration and automated safeguards, but the actual hosting account, public DNS/TLS, production databases, provider credentials, WAF, on-call receiver, off-site backup destination, independent penetration test, staging evidence and jurisdiction-specific legal review have not been supplied or verified in this repository session. No production deployment has been performed.

A passing unit or CI integration test proves code behavior against the test fixtures and disposable infrastructure used by that workflow. It does not prove DNS propagation, certificate issuance, merchant onboarding, SMS delivery to handsets, bank settlement, WAF behavior, operational alert delivery or legal compliance.

## Canonical microservice topology

The SaaS product is not a single database/application with modules. The runtime has explicit bounded service owners:

| Service | Owns | Storage boundary |
|---|---|---|
| Identity Service | Users, credentials, sessions, MFA, roles, permissions, legal acceptance, identity audit | Identity PostgreSQL |
| Commerce Service | Plans, orders, payment attempts/events/refunds, subscriptions/entitlements, wallet ledger, withdrawals, referrals, financial audit | Commerce PostgreSQL |
| CRM Service | Customer lifecycle/projection, Support tickets/messages/internal notes/FAQ, CRM audit | CRM PostgreSQL |
| Analytics Service | Analytics consent, event ingestion, retention and analytics reports/audit | Analytics PostgreSQL |
| Notification Service | Notification preferences/inbox, dispatch state and notification audit | Notification PostgreSQL |
| SaaS API/BFF | Account composition, browser-facing admin BFF, SaaS-only preferences/audit and backup orchestration | SaaS PostgreSQL |

Market Data, Ownership, Portfolio and Screener remain independently owned Market services and their stores. SaaS services do not share the Market database. Caddy routes public requests; it does not host domain logic. Identity/Commerce/CRM/Analytics/Notification each retain their own migrations and runtime DB credentials.

### PostgreSQL cross-service database isolation

- Production migration commands now enforce database-level ACL isolation on every service-owned database: revoke `CONNECT` from `PUBLIC`, revoke it from the other five known service runtime roles when those roles exist on the same PostgreSQL cluster, and grant it only to the owning service runtime role.
- Runtime roles are rejected if they are superuser, database owner, have `CREATEDB`, `CREATEROLE`, `REPLICATION` or `BYPASSRLS`, or inherit another PostgreSQL role. Migration credentials must belong to a distinct, non-privileged owner of exactly their own service database; they cannot be superuser, own peer databases or inherit other roles. Migration-owner credentials are never passed to API containers.
- SaaS backup is the only additional explicitly allowed connection role on the SaaS database. Provision `SAAS_BACKUP_DATABASE_ROLE` to match the username in `SAAS_BACKUP_DATABASE_URL`; the migration verifies that role exists before granting it CONNECT. Its table privileges remain read-only and separately provisioned.
- Production migration containers receive peer runtime role names and peer database names only (not peer passwords) so they can revoke stale explicit CONNECT grants, PUBLIC access and other service database-owner grants. Every API and worker waits for all six service database migrations to complete before it can start. The Analytics legacy import source/target DSNs remain confined to the Analytics migration container and are not exposed to Analytics API/worker processes.
- A live PostgreSQL integration test creates two databases and three independent login roles on the same cluster, deliberately grants cross-database CONNECT, applies the isolation guard, and proves that only each database's owning runtime role can connect. It also proves PUBLIC/outsider connections fail. This is an automated disposable-cluster proof; production DB ACLs still require environment-side verification before release.

Historical tables for service-owned domains may remain in the old SaaS schema for cutover/retention, but the SaaS runtime role receives read-only access to those tables. Active domain writes and authoritative reads go to the owning service APIs.

## Code and CI safeguards added

The current integration branch contains the following code-level safeguards:

- SaaS admin user search/detail, account status, roles, MFA enrollment/confirmation/verification and Identity audit are proxied to Identity. The SaaS projection no longer writes Identity roles or Commerce wallet rows.
- Identity private admin contracts require a service credential, valid acting-user session, superadmin console permission, action-specific permission and fresh session-bound MFA. Privileged Identity session freshness is limited to 15 minutes.
- Financial operations and financial aggregates are obtained from Commerce, Support from CRM, Analytics from Analytics, and notification delivery from Notification. A missing authoritative owner fails closed rather than silently reading old SaaS tables.
- Production Compose has a mandatory saas-release-gate dependency before migrations and dependent services. The gate requires time-bounded evidence for every external launch prerequisite.
- Every production migration container receives the same evidence file read-only. In addition to Compose dependency ordering, all six migration entrypoints independently validate the 14 evidence records before opening any non-loopback database connection. This blocks direct script/container execution and `docker compose run --no-deps` from bypassing the gate. Local disposable CI databases remain usable without production evidence.
- The public Caddy edge depends on all six API services being healthy; each API in turn depends on its owning migration completing successfully. Production Compose configuration fails interpolation when the evidence-file path is absent, and runtime integration tests prove a failed gate prevents both migration and API startup.
- Dedicated Phase 8 and Phase 9 CI steps report the Super Admin API, live Caddy routing, Phase 9 structural checks and Phase 9 runtime gate tests separately from the full-suite discovery run.
- Prometheus is wired to Alertmanager. Alert delivery requires a real HTTPS webhook, a protected bearer-token file and a named on-call owner; no placeholder receiver is accepted by the config renderer.
- CI test definitions cover the independent service databases, service APIs, ownership boundaries, MFA and admin BFF contracts, monitoring configuration and release-evidence validator.

**CI status for a change is determined only by the latest Actions runs on the exact PR head SHA.** A workflow being present, queued or cancelled is not a passing result. Do not merge or promote while any required workflow is pending or red.

## Distributed request limiting and WAF

The six public SaaS APIs now install the shared `shared_security.rate_limit` middleware: Identity, Commerce, CRM, Analytics, Notification and the SaaS BFF. Counters are atomically incremented by a Redis Lua script, so separate Uvicorn workers and replicas of the same service share the same budget. Key namespaces are service-scoped (`tloomberg:rate:v1:<service>:<bucket>:<HMAC(client-IP)>`); the client IP is HMACed and is not stored in plaintext.

Production requires a managed TLS Redis endpoint (`rediss://`), a distinct ACL username/password for each service, and a distinct 32+ character HMAC secret per service. Each ACL should be limited to that service's key prefix and only the required `PING`, `EVAL`, `INCR`, `PEXPIRE` and `PTTL` commands. Compose does not provision Redis; use the protected secret manager to populate the six `*_RATE_LIMIT_REDIS_URL` and `*_RATE_LIMIT_HMAC_SECRET` values. Percent-encode reserved characters in ACL credentials before placing them in a URL.

Uvicorn trusts forwarded headers only from Caddy's fixed Compose address `172.31.240.10`; the application limiter uses the ASGI client address and never parses a user-supplied `X-Forwarded-For` header itself. Readiness pings Redis; a Redis outage or absent Production configuration fails closed with 503. The application does not silently downgrade to process-local counters. Sensitive Identity actions have tighter limits than general API traffic; payment/Wallet writes, Support, Analytics ingestion, Notification and SaaS admin routes have independent service budgets. Health and authenticated internal service contracts are excluded from public-client budgets.

Identity also enforces a database-backed per-phone request ceiling: a transaction-scoped advisory lock serializes concurrent OTP requests for the same normalized phone number, and no more than three challenges are inserted for that phone in a rolling 15-minute window. The Redis middleware is a complementary IP-based control shared across workers/replicas; it does not replace the per-phone database limit or the per-challenge five-attempt verification limit.

The dedicated CI Redis job uses a real Redis server and verifies atomic counters across two independent API instances, service namespace isolation, OTP-specific limits, spoofed forwarded-header resistance, readiness checks and 503 behavior during Redis failure. This proves application behavior against the CI Redis instance, not availability or ACL correctness of the production managed Redis cluster.

**WAF remains a separate external release gate.** Neither Caddy's TLS/security headers nor Redis request budgets are a web application firewall. The target hosting/edge provider must enforce managed WAF/bot rules, origin lockdown, bypass protection and the approved policy. Attach externally observed policy and bypass-test evidence to `web_application_firewall_and_origin_lockdown`; do not mark it verified because the application limiter tests pass.

## Mandatory production evidence

The machine-readable starter register is docs/saas/PRODUCTION_RELEASE_EVIDENCE_TEMPLATE.json. All entries start as blocked. Before Production Compose can start, each entry must be changed to verified with a named accountable owner, an evidence reference, a UTC verification timestamp and a future expiry timestamp.

| Gate | Evidence that must be attached |
|---|---|
| Public DNS and TLS | DNS records resolve to the intended edge, externally verified certificate chain/hostname/renewal and HTTPS redirects |
| Hosting, firewall and network | Hosting account/region, hardened OS, private service network, firewall exposure limited to approved ports, administrative access controls |
| PostgreSQL service databases and roles | Separate production DBs per owner, TLS verify-full, distinct migration/runtime/backup roles, least-privilege grants and connectivity checks |
| Production secrets and rotation | Protected secret manager, independent high-entropy secrets per service, access policy, rotation/revocation procedure and secret-leak response |
| SMS provider sandbox and delivery | Current merchant/account contract, approved sender, API credential, provider sandbox evidence, callback/retry handling and controlled handset delivery verification |
| Payment provider sandbox and callbacks | Official current SnapPay/DigiPay integration packs, merchant credentials, signature verification, idempotent callback handling, refunds and reconciliation tests |
| Bank payout sandbox and reconciliation | Bank/PSP payout contract, protected bank credentials, idempotency, approval controls, failed/reversed payout handling and reconciled sandbox evidence |
| Web application firewall and origin lockdown | Actual edge WAF rules, bot/abuse protections, origin lockdown and documented bypass tests |
| Distributed rate-limit backend | Managed TLS Redis, separate ACL user/key namespace per service, cross-replica counter test and fail-closed outage behavior |
| Independent penetration test | Dated report from an independent qualified tester, severity classification, remediation evidence and retest of critical/high findings |
| Monitoring, alert delivery and on-call | Prometheus targets, Alertmanager receiver, a real delivered/acknowledged alert, host/database/provider telemetry, named on-call owner and escalation/incident exercise |
| Encrypted off-site backup and restore | External object storage, immutable retention, encryption/key custody, remote readback, isolated full restore, measured RPO/RTO and payment/wallet reconciliation |
| Staging load, soak and disaster recovery | Real staging environment, representative load/soak, saturation/failure/recovery tests, dependency interruption and restore drill with measured results |
| Privacy and legal review | Operating entity and jurisdiction review, privacy/terms versions, data map, retention/deletion/cross-border/subprocessor analysis and counsel approval |

Do not put passwords, access tokens, private keys, OTPs, bank credentials or raw customer data in the evidence register. Record redacted document links, change IDs, report IDs or signed evidence references.

## Production Compose enforcement

docker-compose.saas.production.yml requires SAAS_RELEASE_EVIDENCE_FILE and mounts that file read-only into saas-release-gate. The gate validates all 14 entries and fails non-zero if any is missing, stale, unowned, a placeholder or not marked verified. All service migration jobs depend on successful gate completion, so an incomplete evidence register stops the startup chain before schema migrations or app services run.

Before deploying, provision the evidence JSON on the host through the approved release process. It is a controlled release record, not a substitute for the underlying infrastructure and provider tests. The checked-in template is deliberately blocked and must not be copied unchanged as a production approval.

## Prometheus and Alertmanager

Monitoring is a required part of the production Compose stack, not an optional profile. saas-alerting-config renders Prometheus and Alertmanager configuration from protected settings. It requires:

- SAAS_ALERT_WEBHOOK_URL: an HTTPS Alertmanager-compatible webhook endpoint; URLs with credentials, query strings, fragments or example/placeholder hosts are rejected.
- SAAS_ALERT_WEBHOOK_TOKEN_FILE: protected bearer-token file.
- SAAS_METRICS_TOKEN_FILE: separate Prometheus scrape token file.
- SAAS_ONCALL_OWNER: accountable team/person identifier.
- SAAS_ALERTING_CONFIG_HOST_DIR: pre-created shared config directory writable by UID/GID 10001 and readable by the monitoring containers' supplemental group 10001.

Provision the files on the host with the documented ownership/modes; do not store their contents in the repository. Alertmanager is private to the Compose network. Prometheus adds the on-call owner as an external alert label and forwards alerts to Alertmanager. CI validates the generated configuration contract; only a real webhook delivery test can verify the actual destination and escalation path.

The current Prometheus rules cover SaaS API target health, HTTP 5xx rate and p95 latency. Production monitoring still needs host, database, storage, backup, provider, payment, notification and all-service health telemetry plus an exercised on-call escalation. The existence of an Alertmanager container is not proof that an alert was received or acknowledged.

## Remaining implementation and external blockers

### Providers and banking

commerce_service/payments/gateways.py intentionally uses unconfigured SnapPay and DigiPay adapters. It does not guess provider URLs, credentials, signature algorithms or payloads. Real payment initiation/callback/refund verification cannot be implemented safely without the providers' current official integration packs and sandbox credentials. Bank payouts are not a completed production feature. Commerce must continue to reject provider operations until those integrations and reconciliation tests are approved.

Identity OTP and notification delivery code paths can be exercised with test fakes, but real Kavenegar account credentials, sender approval, carrier delivery and webhook/receiving behavior are not established by CI.

### WAF and distributed request limiting

The application limiter is implemented across Identity, Commerce, CRM, Analytics, Notification and the SaaS BFF using atomic Redis counters shared by all workers and replicas. Production still requires six external TLS Redis ACL accounts and the exact per-service key permissions documented in `ops/redis/rate-limit-users.acl.example`; CI exercises Redis ACL key/command boundaries against a real Redis server. This is a distributed application rate limiter, not a WAF.

The managed WAF, bot rules, origin lockdown and bypass protection remain external controls. This repository does not provision the hosting provider's WAF. Verify that direct-origin traffic cannot bypass the WAF and attach its policy/bypass report to the separate `web_application_firewall_and_origin_lockdown` release gate.

### Backups and recovery

Encrypted backup/restore scripts now cover all six independent SaaS databases: SaaS, Identity, Commerce, CRM, Analytics and Notification. SaaS retains its daily/weekly/monthly systemd timers; Commerce, Analytics, Identity, CRM and Notification have a daily service-scoped systemd template that runs backup plus remote read-back with separate credentials. Configure provider-side immutable retention/lifecycle rules and freshness/failure alerts for each remote. CI exercises ephemeral PostgreSQL backup/restore for all six stores, but its local/fake remote is not a production object store. It does not establish real off-site storage, object-lock retention, production key custody, cross-region recovery or an achieved RPO/RTO. Execute and record real remote read-back and isolated restore drills for every owner database, including payment/wallet reconciliation, before release.

### Staging, security and legal

The current saas_staging_load_probe.py is a bounded read-only /health and /ready availability probe. It is not representative load, soak, concurrency, dependency-failure or disaster-recovery testing. A real approved Staging environment is required.

Independent penetration testing, remediation/retest, an incident-response/on-call exercise and privacy/legal review for the actual operating entity and jurisdictions remain mandatory. These cannot be made true by adding unit tests or checking boxes in code.

## Release rule

Keep Phase 9 and the PR in Draft until the exact current head has green required CI, the full production evidence register is verified and unexpired, and the designated release owner approves the documented rollback/recovery plan. No test-only credential, local PostgreSQL instance, fake SMS/payment provider, placeholder webhook, test age identity or disposable storage bucket may be accepted as production evidence.


## External production security acceptance — still blocked

The production release gate intentionally requires current, owned evidence for both
`public_dns_and_tls` and `independent_penetration_test`, plus
`production_secrets_and_rotation`, `hosting_firewall_and_network`,
`web_application_firewall_and_origin_lockdown`, and the other operational gates.
These cannot be completed by GitHub Actions or by source-code changes alone.
No production host/domain, live DNS zone, certificate endpoint, secret-manager
access, WAF configuration, or independent tester report is available in this
repository task. The release evidence template therefore remains blocked; do not
change those gates to `verified` without external evidence and a retest report.

The Notification provider-specific acceptance belongs under
`sms_provider_sandbox_and_delivery`: identify the actual upstream gateway,
retain its official idempotency documentation, run the duplicate-request and
lost-response sandbox cases using the same delivery UUID, and prove that the
provider returns the original result rather than creating a second message.
Until that test is complete, leave
`NOTIFICATION_SMS_WEBHOOK_IDEMPOTENCY_SUPPORTED=false`. SMTP cannot be declared
exactly-once by adding Message-ID headers; uncertain SMTP outcomes require
provider-log reconciliation.
