# SaaS operations runbook

## Scope and non-negotiable boundary

This runbook covers the independently deployed Tloomberg SaaS microservices. Identity, Commerce, CRM, Analytics, Notification and the SaaS BFF each own a separate PostgreSQL database, migration history, runtime credentials and operational lifecycle. Market Data, Ownership, Portfolio and Screener remain separate Market services; no SaaS command may point at a Market/TSETMC database or vice versa. Do not copy database dumps, credentials, environment files, OTP payloads, payment secrets or bank-vault tokens into the Git repository.

The production Compose file is a deployment template, not a live environment. It does not provision your hosting account, production PostgreSQL databases, DNS, WAF, merchant accounts or legal approvals. It deliberately blocks migrations and service startup until the production release-evidence file passes. Each service image and database must be supplied through protected infrastructure configuration.

## Database roles and migrations

For **each service database**, use distinct PostgreSQL identities:

- **Migration owner:** only that service's migration job receives the privileged connection (for example `IDENTITY_MIGRATION_DATABASE_URL`, `COMMERCE_MIGRATION_DATABASE_URL`, `CRM_MIGRATION_DATABASE_URL`, `ANALYTICS_MIGRATION_DATABASE_URL` or `SAAS_MIGRATION_DATABASE_URL`).
- **Runtime application role:** pre-created, non-owner LOGIN role with only the DML/sequence permissions required by that service. Each API/worker gets only its own runtime DSN; never share a database password between services.
- **Backup role:** separate read-only role with CONNECT, schema USAGE, table SELECT and required sequence privileges for that one database. Do not point the SaaS backup role at another service's database.

The migration runner refuses a wrong database name and requires `sslmode=verify-full` for remote PostgreSQL hosts. Supply the CA chain with `sslrootcert` where required. The active SaaS role is intentionally read-only on historical tables that belong to Identity, Commerce, CRM, Analytics and other services; all live domain writes go through the owning service API.

Never run the web process as PostgreSQL superuser, database owner or migration owner. Create the runtime role out-of-band using your database administration/secret-management process; do not embed its password in this repository or in shell history.

### Apply and verify migrations

Run from a trusted deployment environment with the migration-owner connection available:

```bash
python scripts/manage_saas_migrations.py --apply --grant-role "$SAAS_APP_DATABASE_ROLE"
python scripts/manage_saas_migrations.py --check
```

The runner:
- requires `SAAS_MIGRATION_DATABASE_URL` and an exact `SAAS_EXPECTED_DATABASE_NAME` match;
- requires remote database connection strings to explicitly use `sslmode=verify-full` (loopback-only local tests may omit TLS);
- serializes migration runs with a PostgreSQL advisory lock;
- applies migrations in filename/version order, one transaction per migration;
- records SHA-256 checksums and application timestamps in `saas_schema_migrations`;
- refuses if an applied migration file has changed, if an unknown version exists, or if a non-empty schema has no migration ledger;
- grants bounded table DML and sequence access to the pre-created runtime role, but deliberately withholds access to the migration ledger;
- applies matching default privileges for future objects created by the migration owner.

**Existing database adoption is not automatic.** Databases that had migrations applied manually before this ledger existed will be rejected rather than guessed. Before production adoption, an operator must independently verify the exact schema state against all migration files and perform a reviewed, documented baseline-adoption procedure. Do not work around this by deleting schema objects or fabricating migration records.

### Migration rollback

Migrations are forward-only by default. A failed migration transaction rolls back that migration, but previously committed migrations remain applied. Do not edit an already-applied SQL migration to roll it back. Create a separately reviewed corrective migration or restore a verified backup in a controlled recovery window.

## Container build and production-oriented Compose

Build the API image from `Dockerfile.saas` in a controlled CI/release pipeline, scan it, and publish it to a private registry. Promote the exact image digest through staging and production; do not build mutable source independently on each production host. It:
- uses Python 3.12;
- runs as UID/GID 10001, not root;
- includes only the SaaS backend and migration runner;
- exposes the API on port 8000 and has a `/ready` health check.

The production Compose template is `docker-compose.saas.production.yml`. It requires immutable images for each independently deployed API/worker, including Identity, Commerce, CRM, Analytics, Notification, SaaS API and Edge, and uses the same service image digest for that service's migration and runtime jobs. Prefer an immutable registry reference such as `registry.example.com/tloomberg/saas-api@sha256:...`; do not use floating tags such as `latest` or `release-candidate` in production. Configure all required variables through a protected environment or secret manager, not a committed env file. Required values include:

- Immutable image digests for each API/worker, including Identity, Commerce, CRM, Analytics, Notification, SaaS API and Edge.
- A separate migration-owner DSN and runtime DSN for each database (Identity, Commerce, CRM, Analytics, Notification and SaaS); each service-specific migration runner checks its expected database and TLS configuration.
- A read-only backup identity for each database and a separately scoped backup destination; do not reuse SaaS credentials for other service databases.
- Identity-owned secrets: `IDENTITY_OTP_HMAC_SECRET`, `IDENTITY_OUTBOX_FERNET_KEY`, `IDENTITY_ADMIN_MFA_FERNET_KEY`, identity service credentials and provider credentials scoped to the Identity worker. In production, the Kavenegar API key and sender line are supplied only to the Identity SMS worker. The legacy SaaS SMS worker is intentionally excluded from production Compose because the SaaS runtime role is read-only on the historical Identity-owned outbox; do not run both OTP workers in parallel.
- Commerce-owned provider signing keys, payment credentials and financial service credentials; do not reuse Identity secrets.
- `SAAS_TRUSTED_HOSTS` and `SAAS_ALLOWED_ORIGINS`: explicit hostnames and HTTPS origins.
- `SAAS_RELEASE_EVIDENCE_FILE`, `SAAS_ALERT_WEBHOOK_URL`, protected token files, `SAAS_ONCALL_OWNER` and `SAAS_ALERTING_CONFIG_HOST_DIR` as required by the production gate/monitoring renderer.
- `SAAS_OTP_HMAC_SECRET` and `SAAS_OUTBOX_FERNET_KEY` are legacy SaaS fallback secrets for local development only. With Identity enabled in production, OTP HMAC and encrypted outbox secrets belong to Identity (`IDENTITY_OTP_HMAC_SECRET`, `IDENTITY_OUTBOX_FERNET_KEY`); do not provision new account OTP in the SaaS database.

Example invocation after provisioning the database/roles and secrets:

```bash
# Build, scan and publish the release image in CI; copy its immutable digest
# into the protected environment file as SAAS_API_IMAGE.
docker compose --env-file /secure/path/saas.production.env \
  -f docker-compose.saas.production.yml pull
docker compose --env-file /secure/path/saas.production.env \
  -f docker-compose.saas.production.yml up -d
```


Before any service migration, Compose runs `saas-release-gate`. It reads `SAAS_RELEASE_EVIDENCE_FILE` and refuses startup unless all 14 external release gates have current UTC evidence, an accountable owner and an evidence reference. Every independent migration job depends on that gate; service APIs then depend on their own migration job. A missing or stale register stops the chain before schema changes.

Caddy terminates TLS on host ports 80/443 and reverse-proxies to the independent APIs over the private Compose bridge. Set `SAAS_DOMAIN` to the intended public hostname and verify DNS/certificate issuance from outside the host. `/ready` exposes only generic readiness, not database names or secrets. No PostgreSQL or internal service port is published. Containers use read-only roots, tmpfs, dropped capabilities, no-new-privileges and bounded PIDs/logs.

Caddy is assigned static bridge IP `172.31.240.10`; the API is `172.31.240.20`. Uvicorn trusts forwarded headers only from the exact Caddy address, so do not change that IP without updating both the network and Uvicorn allow-list. Confirm that `172.31.240.0/24` does not overlap any host, VPN, cloud VPC or container network. The host firewall should expose only 80/443 (and administrative access from trusted networks), never PostgreSQL or the API container port. The Caddy admin API remains container-local.

The template does not provision your host, DNS records, public TLS validation, managed databases, production secret manager, WAF, provider accounts, independent penetration test, real off-site backup retention, Staging load/DR, or legal review. The application includes a Redis-backed cross-instance distributed limiter, but six managed TLS Redis ACL accounts still require provisioning and verification; the limiter is not a substitute for a managed WAF. These items remain explicit release gates until verified in the target environment.

### Mandatory Production release evidence and monitoring

The saas-release-gate container runs before every service migration. It refuses startup unless the release register includes all 14 current evidence records: DNS/TLS, host/network, each PostgreSQL database and role, secrets, SMS, payments, bank payouts, WAF/distributed rate limits, independent penetration test, monitoring/on-call, off-site backup/restore, staging load/DR, and privacy/legal review. The repository template has every status set to blocked; never mark an item verified without its actual external report, change record or signed approval.

The production evidence file must be owned by UID/GID 10001 and mode 0440 so the unprivileged gate container can read it. Evidence timestamps must be explicit UTC ISO-8601 and have a future expiry. Keep secrets and raw personal data out of evidence references. Do not create an empty evidence file to bypass the check.

Monitoring bootstrap requires a real HTTPS Alertmanager-compatible receiver, separate webhook and Prometheus token files (each owned by UID/GID 10001 and mode 0440), a named accountable on-call owner, and a pre-created alerting config directory owned by UID/GID 10001 with mode 0750. Host provisioning should create the directory with install -d -o 10001 -g 10001 -m 0750. Secret material must be delivered by the secret manager, never printed in command history. Prometheus and Alertmanager remain private to the Compose network. CI uses synthetic credentials and validates generated configuration only; it does not prove delivery to a production receiver. Before release, send a controlled alert to the actual endpoint, verify acknowledgement and rehearse on-call escalation.

The six public SaaS APIs now use the shared Redis-backed distributed limiter. Production requires six service-specific `rediss://` URLs and six independent HMAC secrets, each sourced from the protected secret manager. Give every service a different Redis ACL user/password and restrict its key pattern to `tloomberg:rate:v1:<service>:*`; allow only the limiter's PING/EVAL/INCR/PEXPIRE/PTTL commands. Compose does not install or operate Redis. The APIs fail readiness when Redis is unavailable and return 503 instead of falling back to local counters. Uvicorn trusts forwarded client identity only from Caddy at `172.31.240.10`; do not broaden that allow-list or bypass the edge.

Identity's OTP flow also enforces a separate per-phone ceiling in the Identity PostgreSQL transaction: an advisory lock serializes requests for the same normalized phone and at most three OTP challenges are inserted per phone in a rolling 15-minute window. Each challenge separately permits at most five verification attempts. The Redis layer is IP-based and shared across replicas; it does not replace these phone/challenge controls.

For managed Redis ACL provisioning, start with `ops/redis/rate-limit-users.acl.example`. Create six distinct ACL identities and passwords, each restricted to exactly its own `tloomberg:rate:v1:<service>:*` key pattern and the `PING`, `EVAL`, `INCR`, `PEXPIRE`, and `PTTL` commands. Do not use the default Redis user or share one ACL credential between services. The checked-in ACL file contains placeholders only; replace them in your Redis secret-management process, never commit the resolved file. The Redis CI integration also creates an ACL user at runtime and verifies that an Identity credential cannot write Commerce keys or use unrelated commands.

The managed WAF is still not provisioned by this Compose stack. The production operator must configure the selected edge WAF, bot/abuse rules and origin lockdown, then attach external policy and bypass-test evidence separately from the Redis limiter evidence. Actual provider onboarding, live SMS/payment/bank callbacks, independent penetration testing, host/database exporters, multi-database off-site backups, real staging load/soak/DR and legal/privacy review remain external release gates.

### Deployment and rollback procedure

1. Build one image from a reviewed commit and retain its commit SHA, SBOM and vulnerability-scan result.
2. Publish it to a private registry and record the immutable digest in the release record.
3. Deploy that same digest to staging. Run migration checks, API readiness, provider sandbox smoke tests, a bounded load probe and backup/restore checks.
4. Promote the same digest to production after the release gates are approved. Do not rebuild between staging and production.
5. Keep the previous known-good image digest and deployment environment record available for rollback.

Application rollback and schema rollback are different operations. Prefer rolling the application back to a backward-compatible prior image while keeping the schema forward-compatible. The migration runner intentionally has no automatic down-migrations. If a schema change is destructive or incompatible, stop the rollout and use a separately reviewed recovery plan; do not edit migration history or delete ledger entries to force a downgrade. A production database restore is a disaster-recovery action that requires explicit approval, a verified backup, a maintenance window and reconciliation of payments/wallet transactions that occurred after the backup.

## Phone OTP, superadmin bootstrap and SMS outbox

The account and phone-OTP flow is owned by **Identity**, not by the legacy SaaS tables:

- `POST /auth/phone/request` writes the HMAC-protected challenge and encrypted delivery message to Identity's `phone_verifications` and `notification_outbox` tables.
- The Compose `identity-sms-worker` runs `scripts/identity_sms_worker.py` and reads only the Identity database/outbox. It decrypts the destination in memory, sends through the configured Kavenegar HTTPS adapter, and records bounded retry/failure state. It must not read the SaaS or Commerce database.
- Identity uses its own `IDENTITY_OTP_HMAC_SECRET`, `IDENTITY_OUTBOX_FERNET_KEY`, `IDENTITY_DATABASE_URL`, provider credential and approved sender. Keep the provider API key scoped to the worker. Do not reuse SaaS or Commerce secrets.
- `SAAS_SUPERADMIN_PHONE_E164` is supplied to Identity as the bootstrap phone and must be stored only in the protected secret manager. After the phone is verified, Identity assigns the initial `superadmin` role and records the Identity audit event.
- The legacy `saas-sms-worker` and SaaS outbox schema must not be treated as the owner of new account/OTP operations. Retain legacy data only for an explicit migration or retention purpose.
- Do not put the bootstrap phone, Kavenegar API key, sender line, OTP or database URLs in Git, HTML, JavaScript, GitHub Pages configuration, logs or chat. The public `docs/analytics-config.js` contains only the API base URL and is intentionally blank until deployment.
- The SMS worker logs aggregate counts and error classes only. Provider response bodies, phone numbers, OTPs, message contents and API keys are not written to logs.
- Provider acceptance is not equivalent to handset delivery. When a user reports a missing code, inspect the provider dashboard using the provider's protected portal; never ask the user to send their OTP to support.

A verified real login requires a provisioned SaaS database/API host, valid Kavenegar API key and approved sender, the protected bootstrap phone secret, HTTPS/DNS, and a same-site frontend/API cookie topology. With the repository's current HttpOnly `SameSite=Lax` session cookie, use a custom site domain and an API subdomain under the same registrable domain (or a same-origin reverse proxy). The default GitHub Pages hostname and a separately rooted API hostname are not a reliable cross-site cookie setup.

The repository integration tests use synthetic phone numbers and a fake SMS sender. They never send a real SMS. A passing CI run validates the Identity worker code path, not provider credentials, sender approval, billing, carrier delivery or production OTP receipt.

## Backup and restore

The platform includes encrypted backup/restore tooling for all six independent SaaS databases. The Super Admin catalog manages only the SaaS database; Commerce, Analytics, Identity, CRM and Notification are handled by service-scoped scripts and the daily systemd template. A SaaS dump is never treated as a backup of another service-owned database. Every service uses its own read-only backup role, age recipient, local directory and off-host remote; private restore identities remain in a separate recovery vault.

For Commerce, Analytics, Identity, CRM and Notification, install `deploy/systemd/tloomberg-service-offsite-backup@.service` and `deploy/systemd/tloomberg-service-offsite-backup@.timer`. Create one `/etc/tloomberg/<service>-backup.env` file per owner with its dedicated DSN, expected database, backup directory, age public recipient, rclone remote, `PGPASSFILE` and service-specific `RCLONE_CONFIG`. The unit runs as `tloomberg-backup`, is sandboxed, and writes only below `/var/backups/tloomberg`. Enable one timer per service after installing the repository at `/opt/tloomberg`. Non-SaaS remote pruning is intentionally delegated to a verified provider-side lifecycle/Object Lock policy; upload tools do not delete remote objects.

The backup script requires:
- `SAAS_BACKUP_DATABASE_URL`: a dedicated read-only backup-role connection to the SaaS database.
- `SAAS_EXPECTED_DB_NAME`: exact result expected from `SELECT current_database()`.
- `SAAS_BACKUP_DIR`: private directory outside the Git checkout.

The scripts require `psql`, `pg_dump`, `pg_restore`, `sha256sum` and `age`. Use a protected `.pgpass` or PostgreSQL service file rather than a password-bearing DSN. For non-loopback database hosts, include `sslmode=verify-full` in each runtime, migration, backup and restore connection string; provide the provider CA via `sslrootcert` when it is not in the system trust store. The backup script requires `SAAS_BACKUP_DATABASE_URL` for a dedicated read-only backup role and an `SAAS_BACKUP_AGE_RECIPIENT` public key, writes a custom-format `.dump.age` archive and SHA-256 sidecar with owner-only permissions, and never reads the private identity. Store the private `age` identity only in a secret manager or offline recovery vault.

Run backup from a trusted host and transfer both files using `scripts/saas_offsite_backup.sh` to an encrypted, access-controlled rclone remote. The uploader refuses plaintext, verifies the local SHA-256, uses immutable copy semantics and reads the remote objects back to verify their content. The systemd service/timer templates provide a daily UTC schedule. Configure provider-side object-lock/retention, rclone credentials, age identity custody, alerting on job age/failure and RPO/RTO at the actual hosting/storage provider. These external settings are not created by the repository.

For restore verification, use a pre-created, empty PostgreSQL database on a separately confirmed non-production cluster. Required variables:
- `SAAS_BACKUP_FILE` (the `.dump.age` archive).
- `SAAS_BACKUP_AGE_IDENTITY` (the protected private identity that matches the recipient key).
- `SAAS_RESTORE_VERIFY_DATABASE_URL`.
- `SAAS_RESTORE_VERIFY_EXPECTED_DB_NAME`.
- `SAAS_PRODUCTION_DB_NAME`.
- `TMPDIR` should point to a private temporary directory with sufficient free space for the decrypted dump.

The script verifies the checksum of the encrypted archive, decrypts it using the protected identity, checks the custom-format archive, rejects a database name equal to the configured production name, refuses a non-empty target schema, and restores in a single transaction without DROP/CLEAN. Unencrypted `.dump` files are refused unless `SAAS_BACKUP_ALLOW_UNENCRYPTED=true` is explicitly set for a controlled local test. It then checks required core SaaS tables. The name check cannot prove that a different DB name is not on the production cluster: the operator must independently verify the target host/cluster. Never run the verification script against production.

### Verified CI rehearsal

The Phase 9 CI workflow now provisions a disposable PostgreSQL 16 service, applies all migrations, generates an ephemeral `age` key pair, creates an encrypted custom-format backup, restores it into a separate empty database using the private test identity, and verifies the restored schema. The workflow uses PostgreSQL 16 client tools to match the service version. This validates encryption/decryption and restore in a clean ephemeral environment; it is **not** evidence of off-host storage, production key custody, long-term retention or a real disaster-recovery drill.

After a real restore drill, also compare expected row counts, sample critical records, validate payment/wallet invariants and record measured recovery time.

## Staging performance probe

A bounded, read-only load probe is available at `scripts/saas_staging_load_probe.py`. It is intended for an explicitly approved staging deployment only. It refuses HTTP URLs, local/private IPs, internal/test-only hostnames, path/query-bearing URLs, an unconfirmed hostname or missing non-production attestation. At runtime it resolves DNS and refuses any non-public address.

Required protected environment:

- `SAAS_LOAD_TEST_BASE_URL`: bare HTTPS origin, e.g. `https://staging-api.example.com`.
- `SAAS_LOAD_TEST_CONFIRM_HOST`: exact lowercase hostname from the URL.
- `SAAS_LOAD_TEST_APPROVAL=I_CONFIRM_NON_PRODUCTION_STAGING`: explicit operator attestation.
- Optional bounds: `SAAS_LOAD_TEST_DURATION_SECONDS` (1–120), `SAAS_LOAD_TEST_REQUESTS_PER_SECOND` (1–10) and `SAAS_LOAD_TEST_CONCURRENCY` (1–25).

Run:

```bash
python scripts/saas_staging_load_probe.py
```

It sends only GET requests to `/health` and `/ready`, does not follow redirects, and reports response counts plus p50/p95/max latency. It never prints response bodies, query strings, tokens or request headers. Any non-2xx response or network failure makes the command return non-zero.

This harness is a safe first-pass availability/latency check, not a benchmark or a full load/soak/failure test. Run only in a change-approved staging window, start with low limits, monitor database connections and host resources, and record the build, host, test bounds, observed latency and errors. Do not infer production capacity, SLOs or autoscaling thresholds from this probe.

## Monitoring and alerting requirements

`saas_core.auth.api` exposes the SaaS Prometheus endpoint at `/internal/metrics`, protected by `SAAS_METRICS_TOKEN`. Production Compose starts private Prometheus and Alertmanager services; monitoring is not hidden behind an optional profile. `saas-alerting-config` renders the Prometheus/Alertmanager files from the protected webhook, token and on-call settings. The metrics route is not proxied by Caddy and no monitoring service has a public host port. This wiring is deployable code, but it does not prove that a live webhook has delivered or an operator has acknowledged a page. The following telemetry is required before public traffic:

- API availability, readiness, request latency, HTTP 5xx rate and database connection failures.
- Authentication failures and OTP request/verification anomalies, aggregated without full phone numbers or secrets.
- Authorization denials and privileged admin actions, with audit-log review.
- Pending/stuck payment orders, provider verification failures and gateway-event reconciliation backlog.
- Wallet ledger balance/reconciliation anomalies and withdrawal queues.
- Notification outbox age/retries/failures.
- Database storage, connection saturation, slow queries, backup freshness and restore-test age.
- Analytics retention-purge success/failure and support queue age.

Use redacted structured logs with request correlation IDs. Never log passwords, raw session tokens, OTPs, secret values, raw bank tokens, full payment credentials or private ticket content. Prometheus route labels are limited to method, registered route template and status. Provision `SAAS_ALERT_WEBHOOK_URL` as a real HTTPS Alertmanager-compatible receiver, `SAAS_ALERT_WEBHOOK_TOKEN_FILE` and `SAAS_METRICS_TOKEN_FILE` as owner-10001/group-10001 mode-0440 secret files, `SAAS_ONCALL_OWNER` as the accountable team/person and `SAAS_ALERTING_CONFIG_HOST_DIR` as a pre-created owner-10001/group-10001 mode-0750 directory. The renderer rejects symlinked, foreign-owned, world-accessible or group-writable secret files. The webhook endpoint and token are not provided by this repository.

Create the host files and directory using the secret manager's secure delivery mechanism, then set ownership/modes (`10001:10001`, token files `0440`, directory `0750`). Do not echo token values into shell history or CI logs. CI only validates the config structure using synthetic credentials; it does not send a real alert. Before release, send a controlled test alert to the actual endpoint, verify receipt/acknowledgement and rehearse escalation to the named on-call owner. Add host, database, object-storage, payment/SMS provider, all-service readiness, backup freshness and notification-delivery exporters before defining production SLOs.

## Incident response

1. **Detect and preserve:** record UTC detection time, affected service/environment, alert evidence and current deployment identifier. Preserve relevant logs and audit records without copying secrets or unnecessary personal data.
2. **Contain:** restrict or disable the affected API/route/provider credential; revoke affected sessions; suspend compromised staff accounts; isolate the host/database when compromise is suspected. Do not delete evidence.
3. **Assess:** identify data, users, transactions, credentials and jurisdictions affected. Check admin audit logs, provider dashboards, wallet/payment reconciliations and backup integrity.
4. **Recover:** rotate exposed secrets, restore from a verified clean backup only under the approved recovery procedure, deploy a reviewed fix and verify critical invariants.
5. **Communicate:** notify internal owners and providers. Determine legal/regulatory/customer notification duties with qualified counsel for the applicable jurisdictions and actual incident facts.
6. **Learn:** preserve a timeline, root cause, impact, recovery time and corrective actions; update the threat model and tests.

Assign named incident commander, technical lead, communications owner and legal/privacy contact before launch. Run a tabletop exercise and record its outcomes.

## Legal/privacy review inputs

Before accepting real users, document the operating entity, user and provider locations, categories of personal/financial data, hosting and backup countries, subprocessors, cross-border transfers, retention/deletion, payment and consumer obligations, support/analytics consent language, incident-notification rules and the user's rights/contact channel. Obtain advice for the actual jurisdictions; this runbook is not legal advice and does not assert that any particular regime applies.

## Same-origin browser session and privileged MFA

The production Edge image serves the public login, admin, terms and privacy HTML pages from `/srv/saas` on the same HTTPS origin as the API. Browser calls use `/api/v1/*`; Caddy strips that prefix before forwarding to the internal FastAPI service. This is intentional: keep the browser session cookie first-party (`HttpOnly; Secure; SameSite=Lax`) rather than depending on third-party cookies from a separate GitHub Pages/API origin. The GitHub Pages copy is only a preview and fails closed for authentication requests.

Identity is the sole owner of administrator MFA state and secrets. SaaS BFF endpoints proxy MFA status, setup, confirmation and verification to Identity; they do not write `saas_core.user_admin_mfa` when Identity is enabled. The seed is encrypted with `IDENTITY_ADMIN_MFA_FERNET_KEY`, distinct from the Identity outbox key and every other service key. Super Admin administrative operations require `superadmin.console.access`, the action-specific permission, and a session-bound MFA verification no older than 15 minutes. TOTP counter replay is rejected by Identity. Configure and test authenticator recovery before enabling live administrators.

Registration remains disabled until the owner/legal reviewer publishes the final terms and privacy documents and the exact immutable versions are configured as `SAAS_TERMS_VERSION` and `SAAS_PRIVACY_VERSION`. Empty, placeholder or mismatched versions fail closed. Signup OTP challenges bind the versions at request time; legal acceptance rows are append-only. Do not set arbitrary version strings to bypass this gate.
