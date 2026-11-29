# Tloomberg Platform PostgreSQL backup, retention and restore

## Scope and security boundary

The Super Admin backup catalog currently manages only the dedicated SaaS PostgreSQL database. The platform also has separate encrypted scripts for Commerce and Analytics, plus service-scoped backup/restore tools for Identity, CRM and Notification. Every tool uses only its service-owned database credentials; none may target Market Data, Collector, TSETMC, shareholder or investor-holdings databases.

Backup management in the SaaS Admin Console is available only to the
Super Admin role. The API enforces both `superadmin.console.access`,
`backups.manage` and the existing recent-session MFA requirement. The
permission is granted only to `superadmin` in both authorization authorities:

- `saas_core/schema/015_superadmin_backup_permission.sql`
- `identity_service/schema/002_superadmin_backup_permission.sql`

The browser receives backup metadata only. Archive bytes, database passwords,
the age private identity and the rclone configuration are never returned by
the API or stored in frontend code.

## Backup validation pipeline

`scripts/saas_db_backup.sh` uses a dedicated read-only PostgreSQL backup
account, not the application runtime or migration account. Its connection
string must not embed a password; authentication is provided through a
protected `PGPASSFILE`. Remote PostgreSQL connections require
`sslmode=verify-full`.

For each backup it:

1. Confirms the connected database name equals `SAAS_EXPECTED_DB_NAME`.
2. Creates a PostgreSQL custom-format dump with `pg_dump`.
3. Validates the dump catalog with `pg_restore --list`.
4. Encrypts it with the public age recipient key.
5. Writes a SHA-256 sidecar and atomically publishes the encrypted archive.

The backup is not reported as successful until
`scripts/saas_offsite_backup.sh` uploads the encrypted file and checksum to
the configured rclone remote, reads both objects back, and verifies the
remote archive digest and checksum contents against the local digest.
The off-host directory is partitioned by retention class.

The application image contains PostgreSQL 16 client tools, age and rclone.
The age **private** identity is not mounted into the API service; it belongs
in a separately protected restore environment.

## Retention policy

Retention is scoped independently by backup class. Rotation occurs only
after the newly created archive has passed local validation and remote
read-back verification.

| Class | Retention | Storage path |
|---|---:|---|
| Daily | Latest 1 verified version | `daily/` |
| Weekly | Latest 4 versions | `weekly/` |
| Monthly | Latest 12 versions | `monthly/` |
| Before Migration | No automatic deletion | `migration/<migration_id>/` |

The daily rotation removes only older daily archive/checksum pairs. It never
touches weekly, monthly or migration archives. Weekly and monthly rotations
also operate only within their own class. Migration snapshots are excluded
from every automatic prune path and remain available for manual review and
approval.

The remote upload uses `rclone copyto --immutable --checksum`. The remote
retention step then removes only older objects within the same class. If the
storage provider has an Object Lock policy that temporarily forbids deletion,
the operation keeps the extra remote object and reports a retention-deferred
warning; it does not delete a local archive before remote verification.

## Admin Console

After applying the new SaaS and Identity migrations and deploying the updated
SaaS API image, sign in with the Super Admin account, complete MFA, and open
**بک‌آپ و بازیابی** in the Admin Console.

The protected endpoints are:

- `GET /admin/backups` — safe catalog metadata and local checksum/age-header verification.
- `POST /admin/backups` — create a daily, weekly, monthly or Migration backup.

For Migration snapshots, provide a unique 3–80 character identifier
(`A-Z`, `a-z`, digits, dot, underscore and hyphen). The ID is used as a
separate directory name in local and off-host storage. It is also included in
the audit event.

The API serializes backup operations across workers. A second manual or
scheduled run cannot overlap the create/upload/retention sequence.

## Production provisioning

The repository intentionally contains no real database password, rclone
credential or age recipient/private identity. Before deployment, provision
the following on the production host:

1. A PostgreSQL backup login with only `CONNECT`, schema `USAGE`, and
   `SELECT` on the SaaS tables/sequences. Do not reuse the API runtime role.
2. A mode-0600 `.pgpass` file for that backup account, readable by UID 10001
   (the SaaS API container user). Set `SAAS_BACKUP_DATABASE_URL` without an
   inline password and with `sslmode=verify-full`.
3. A private local backup directory outside the repository, mounted at
   `/var/backups/tloomberg-saas`. It must be writable by UID/GID 10001.
4. An rclone configuration for a separately hosted storage account/bucket,
   readable only by the backup/API service account. Set
   `SAAS_BACKUP_REMOTE` to the named rclone remote (for example
   `private-s3:tloomberg-saas`).
5. The age public recipient in `SAAS_BACKUP_AGE_RECIPIENT`. Keep its
   corresponding private identity in the independent restore environment,
   not in the application container.

The Compose variable names and host paths are documented in
`.env.saas.example`. The production `saas-api` service mounts the backup
directory read/write and the `.pgpass` and rclone configuration read-only.
Use owner/mode settings that permit UID 10001 to read the secret files without
making them readable by other users. Never commit the files or their content.

Before deploying the updated service, apply and verify these additive
migrations using the migration-owner connections:

```bash
python scripts/manage_saas_migrations.py --apply
python scripts/manage_saas_migrations.py --check
python scripts/manage_identity_migrations.py --apply
python scripts/manage_identity_migrations.py --check
```

Verify the Compose configuration with the real protected environment, then
build and deploy the new immutable SaaS API image. This repository change alone
does not configure the production host, create cloud credentials, or enable
the production timers.

## Automated schedules

The daily timer is scheduled for 02:30 UTC; weekly for Sunday 03:30 UTC; and
monthly for day 1 at 04:00 UTC. Install and enable the four systemd units:

- `deploy/systemd/tloomberg-saas-offsite-backup.service`
- `deploy/systemd/tloomberg-saas-offsite-backup.timer`
- `deploy/systemd/tloomberg-saas-offsite-backup-weekly.service`
- `deploy/systemd/tloomberg-saas-offsite-backup-weekly.timer`
- `deploy/systemd/tloomberg-saas-offsite-backup-monthly.service`
- `deploy/systemd/tloomberg-saas-offsite-backup-monthly.timer`

For a host-managed schedule, copy the files to
`/etc/systemd/system/`, provision `/etc/tloomberg-saas/backup.env` and the
rclone config, then run:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now tloomberg-saas-offsite-backup.timer
sudo systemctl enable --now tloomberg-saas-offsite-backup-weekly.timer
sudo systemctl enable --now tloomberg-saas-offsite-backup-monthly.timer
```

The scheduled service and the Super Admin API use the same filesystem lock so
they cannot race each other's retention operations.

## Identity, CRM and Notification backups

The Super Admin catalog does not imply that one SaaS dump contains the other service stores. Use the service-scoped tools from a protected operations host or approved backup runner:

- `scripts/service_db_backup.sh identity|crm|notification` creates a custom-format dump through that service's SELECT-only PostgreSQL role, checks the database name and remote `sslmode=verify-full`, age-encrypts it, writes a SHA-256 sidecar and publishes atomically outside the Git checkout.
- `scripts/service_db_restore_verify.sh identity|crm|notification <archive.dump.age>` verifies checksum and encryption, decrypts with a protected private identity, checks target database identity and emptiness, restores in a single transaction and verifies service-specific required tables.
- `scripts/service_offsite_backup.sh identity|crm|notification <archive.dump.age>` uploads the immutable archive and checksum to that service's rclone remote, reads both back and verifies their content.

Provision distinct read-only DB logins, protected PGPASSFILE credentials, private directories, age recipients and off-host remotes for each service. Do not share service backup passwords or age keys. Private restore identities belong in a separate recovery vault. Use service-scoped `PGPASSFILE` and `RCLONE_CONFIG` files; never put passwords in database DSNs.

The daily timer template runs Commerce, Analytics, Identity, CRM and Notification separately at 02:30 UTC with a 20-minute randomized delay. SaaS retains its existing daily/weekly/monthly timers. Install the template units and create one protected environment file per service:

```bash
sudo install -d -o root -g tloomberg-backup -m 0750 /etc/tloomberg
sudo systemctl daemon-reload
sudo systemctl enable --now tloomberg-service-offsite-backup@commerce.timer
sudo systemctl enable --now tloomberg-service-offsite-backup@analytics.timer
sudo systemctl enable --now tloomberg-service-offsite-backup@identity.timer
sudo systemctl enable --now tloomberg-service-offsite-backup@crm.timer
sudo systemctl enable --now tloomberg-service-offsite-backup@notification.timer
```

The host must install this checkout at `/opt/tloomberg`, create the `tloomberg-backup` service account, provision `/var/backups/tloomberg`, and create `/etc/tloomberg/<service>-backup.env` files with that service's DSN, expected database name, directory, age recipient, rclone remote, `PGPASSFILE` and `RCLONE_CONFIG`. Restrict each file and credential config to mode 0600 and grant the backup user access only to its own service secrets and storage destination. Use provider-side lifecycle/retention policies and independent backup freshness alerts; the non-SaaS upload scripts intentionally never prune remote objects.

The Phase 9 CI job creates disposable PostgreSQL databases for all five owner services plus the SaaS DB, applies each service's migrations, seeds owned records, verifies read-only backup roles, creates encrypted archives, restores into isolated databases and checks restored data. This validates tooling against ephemeral PostgreSQL only; it does not prove production host provisioning, real remote retention, key custody or measured RPO/RTO.

## Isolated restore drill

`scripts/saas_db_restore_verify.sh` verifies the SHA-256, decrypts using the
protected `SAAS_BACKUP_AGE_IDENTITY`, validates the archive, checks the target
database name and refuses the configured production database. The target must
be pre-created and empty; restore is single-transaction.

Required variables:

- `SAAS_BACKUP_FILE`
- `SAAS_RESTORE_VERIFY_DATABASE_URL`
- `SAAS_RESTORE_VERIFY_EXPECTED_DB_NAME`
- `SAAS_PRODUCTION_DB_NAME`
- `SAAS_BACKUP_AGE_IDENTITY`

The CI PostgreSQL job creates the SaaS schema, a dedicated read-only backup
role, an age-encrypted archive and an isolated scratch restore. CI uses a
temporary database and fake rclone tests; it does not upload to a real cloud
bucket. Production readiness still requires a real remote upload/read-back
and a periodic restore drill from the separately hosted copy.
