# Phase 0 — Database and Storage Audit

**Repository:** `ITMAhDIK/tsetmc_site`  
**Branch:** `Data_Pipeline`  
**Audit date:** 2026-12-06  
**Scope:** Repository-level schema, ownership, connection and backup inspection. No live database was opened.

## 1. Database inventory

| Store | Engine | Owner | Access / write policy evidenced | Schema / migration location | Backup / restore evidence | Live health |
|---|---|---|---|---|---|---|
| TSETMC holdings source | SQLite | Upstream collector/pipeline | Market Data, Ownership and legacy Market API use read-only connections; production source mount is `:ro` | External source DB; code references market/ownership tables | Not documented in this repository's reviewed backup runbook; upstream owner must provide evidence | Not inspected |
| Site Sidecar | SQLite | Market refresh/projection pipeline | Refresh worker writes rebuildable projections; read APIs open query-only/read-only connections. Watchlist and saved filters are durable state currently colocated | `server.py` Sidecar DDL and refresh routines | Rebuildable tables can be reconstructed from source; watchlist/saved filters are not source-derived. Backup policy for durable state not verified | Not inspected |
| Identity | PostgreSQL | Identity Service | Dedicated DB URL, expected DB name and low-privilege runtime role; Identity Service owns writes | `identity_service/schema/`, migration scripts | No dedicated Identity backup/restore script found in the complete tracked tree | Not inspected |
| Commerce | PostgreSQL | Commerce Service | Dedicated DB URL, expected DB name and low-privilege runtime role; Commerce Service owns writes | `commerce_service/schema/`, migration scripts | `scripts/commerce_db_backup.sh`, restore verification and offsite script exist | Not inspected |
| SaaS Core | PostgreSQL | SaaS Core | Dedicated DB URL, expected DB name and low-privilege runtime role; SaaS Core owns remaining SaaS state | `saas_core/schema/`, migration scripts | `scripts/saas_db_backup.sh`, restore verification, offsite upload and runbook exist | Not inspected |
| Analytics | PostgreSQL | Product Analytics Service | Dedicated DB URL, expected DB name and low-privilege runtime role; Analytics API/retention worker own writes | `analytics_service/schema/`, migration scripts | `scripts/analytics_db_backup.sh`, restore verification and offsite script exist | Not inspected |
| CRM | PostgreSQL | CRM Service | Dedicated DB URL, expected DB name and low-privilege runtime role; CRM Service owns writes | `crm_service/schema/`, migration scripts | No dedicated CRM backup/restore script found in the tracked tree | Not inspected |
| Notification | PostgreSQL | Notification Service | Dedicated DB URL, expected DB name and low-privilege runtime role; Notification API/worker own writes | `notification_service/schema/`, migration scripts | No dedicated Notification backup/restore script found in the tracked tree | Not inspected |

## 2. Ownership boundary verification

The branch's `docs/architecture/DATA_OWNERSHIP.md` is the current ownership baseline:

- TSETMC holdings SQLite is upstream-owned and is not rebuilt by the site.
- Sidecar is a mixed store: rebuildable market/ownership projections plus durable legacy `watchlist` and `saved_filters` state.
- Identity, Commerce, SaaS, Analytics, CRM and Notification PostgreSQL stores are separately owned.
- Market APIs share a read-only source/projection data plane; they do not own independent copies of market facts.
- Cross-service records use stable identifiers and explicit APIs/projection contracts, not cross-database foreign keys.
- No service may write another service's owned tables without an explicit approved contract.

The Data Platform must therefore begin with read-only adapters/contracts, not a shared-database rewrite.

## 3. SQLite details observed in source

### 3.1 Source database

Code references these source tables:

- Market: `companies`, `equity_universe`, `company_daily`, `trading_days`.
- Ownership: `shareholder_holdings`, `shareholders`, `shareholder_id_xref`.
- Provenance/deduplication: optional `source_observations`.
- Corporate action data is consumed through source/derived fields; the complete live source schema was not available.

Source database is opened with URI `mode=ro` and `PRAGMA query_only=ON` in the legacy API and new Market Data paths.

### 3.2 Sidecar

Important projection tables include:

- `site_watch` (primary key `ins_code`)
- `site_company_daily_dedup` (composite primary key `ins_code,date`)
- `site_excluded_holder_rows` (composite key `ins_code,date,id_scheme,shareholder_id`)
- `site_holder_latest` (composite key `ins_code,id_scheme,shareholder_id`)
- `site_shareholder_names` (composite key `id_scheme,shareholder_id`)
- `site_investors` (composite key `id_scheme,shareholder_id`)
- `site_symbol_holdings`
- `site_corp_action_counts`
- `site_holder_history` (dated holder observation ledger)
- `site_meta` (refresh, schema and fingerprint metadata)
- `watchlist` and `saved_filters` (durable legacy state, not rebuildable projections)

The source code defines indexes for holder scheme, latest date and latest-date/ownership ordering. Actual deployed index state, table sizes and query plans were not inspected.

### 3.3 Refresh safety and performance notes

- `site_api.refresh_worker` runs the projection rebuild in a separate process and uses process locks.
- `server.py` invalidates the readiness marker before rebuilding projections.
- `_stream_insert` reads and writes in batches of 20,000 rows to avoid materializing multi-million-row result sets in memory.
- A full projection refresh still contains operations such as grouped source queries and a full historical-holder materialization; no runtime duration or peak RAM was measured in this audit.
- Source fingerprint currently uses file size and integer mtime.
- No atomic generation/swap of a fully separate Sidecar database was verified; current refresh mutates the projection tables in the Sidecar and invalidates readiness during rebuild.

## 4. PostgreSQL details observed

- Production Compose requires separate DB URLs and expected database names for Identity, Commerce, Analytics, SaaS, CRM and Notification.
- Migration jobs are separate from API runtime services and use pre-created application roles.
- Identity and Commerce code verify production SSL settings and database identity; other services have their own production validation/readiness paths.
- Schema migrations are service-owned and located under each service's `schema/` directory.
- Pool limits are configurable for several APIs.
- The actual PostgreSQL server version, topology, storage sizes, role grants, connection counts, vacuum state, replication and backup health were not queried.

## 5. Backup and recovery findings

### Verified repository evidence

- SaaS runbook describes custom-format `pg_dump`, `pg_restore --list` validation, age encryption, SHA-256 checksums, off-host upload/read-back verification and retention classes.
- Commerce and Analytics have separate backup scripts and restore verification scripts.
- SaaS backup is explicitly restricted to SaaS DB and must not point at market/collector databases.
- Backup files are intended to be stored outside the Git repository.

### Gaps / unknowns

- No dedicated Identity, CRM or Notification backup scripts were found in the complete tracked tree.
- No in-repository runbook establishes the backup/restore policy for the upstream TSETMC holdings SQLite source.
- Sidecar includes durable `watchlist` and `saved_filters`; the ownership document classifies them as non-derived state, but no dedicated backup/recovery drill for these rows was verified.
- Existing scripts/docs do not prove a production backup actually ran or that a restore drill succeeded on the live host.

**Finding F0-DB-001 — Backup coverage cannot be verified for every durable store**  
Severity: MEDIUM (until host-level evidence is obtained).  
Impact: A service may have migrations and runtime DB isolation but no demonstrated recoverable backup path.  
Resolution: Owners of Identity, CRM, Notification, Market source and Sidecar durable state must provide backup policy, latest successful backup metadata, off-host verification and isolated restore evidence. Do not create/modify production backup jobs in Phase 0.

## 6. Storage assessment

- Git tree contains 359 tracked files and no tracked SQLite, `.db` or Parquet data store.
- Committed sector registry JSON is 165,597 bytes and appears at two paths with the same blob SHA.
- Fourteen preview workbooks total 1,127,757 Git object bytes.
- Actual production DB size, table/index size, raw archive size, backup size, filesystem free space and growth rate are unknown.
- Object storage, S3-compatible service, Parquet archive and a versioned published-release store are target architecture concepts, not verified deployed components in this repository.

No future storage estimate is made because actual data volume, retention, compression and ingestion growth are unavailable.

## 7. Required safe follow-up measurements

Run only against an approved snapshot or a read-only production role:

1. SQLite `PRAGMA database_list`, `sqlite_master`, `table_info`, index catalog and bounded row counts.
2. SQLite file sizes and WAL/SHM sizes from filesystem metadata.
3. PostgreSQL `current_database()`, server version, schema/table/index sizes, role grants, pool config and safe catalog metrics.
4. Backup catalog metadata and checksum verification without decrypting secrets in the audit environment.
5. Isolated restore drills for every durable DB and Sidecar user-state component.
6. Storage growth estimate using measured bytes/rows and actual retention.

