# Phase 0 — Data Inventory and Source Audit

**Repository:** `ITMAhDIK/tsetmc_site`  
**Branch:** `Data_Pipeline`  
**Audit date:** 2026-12-06  
**Evidence basis:** branch source, schemas, deployment templates and committed static artifacts. Live database measurements are not available.

## 1. Inventory conventions

- **Verified** means directly supported by code, schema, deployment or static artifact inspected on this branch.
- **Unknown / not measured** means no live source database or production host was available. It must not be interpreted as zero.
- Canonical domain databases remain service-owned. A Data Platform projection is not a new source of truth.
- Do not print shareholder or account-level records in audit reports.

## 2. Dataset inventory

| Dataset ID | Dataset / domain | Source and owner | Storage / schema evidence | Time field and historical coverage | Count / freshness | Incremental support | Access / limitations |
|---|---|---|---|---|---|---|---|
| MKT-RAW-01 | TSETMC instrument and market source | TSETMC upstream; upstream collector/pipeline owns source DB | External SQLite file; code references `companies`, `equity_universe`, `trading_days` | `trading_days.date`; actual min/max not measured | Live record count and file size unknown | Source refresh behavior belongs to upstream collector; site consumes read-only | Internal source; not tracked in repository |
| MKT-RAW-02 | Shareholder observations / holdings | TSETMC endpoints via upstream collector; upstream pipeline owns source DB | SQLite tables referenced: `shareholder_holdings`, `shareholders`, `shareholder_id_xref`, `company_daily`; optional `source_observations` | `shareholder_holdings.date`, `jalali_date`; actual coverage unknown | Live row count unknown | Upstream ingestion supports historical observations; exact idempotency/late-arrival contract not established by this repository audit | Restricted/internal raw source; do not export raw records |
| MKT-RAW-03 | Source provenance and endpoint observations | Upstream collector/pipeline | Optional SQLite `source_observations` table referenced by duplicate/mirror detection code | `row_date`, endpoint and request reference; actual coverage unknown | Existence and row count not checked against live DB | Potential replay/provenance input; actual completeness unknown | Internal; optional table means compatibility code tolerates absence |
| MKT-REF-01 | Instrument lookup projection | Derived by refresh worker from source DB | Sidecar `site_watch`; fields include `ins_code`, symbol, company, market, first/latest date and latest market values | `first_date`, `latest_date`; derived from `company_daily` | Live row count unknown; refresh metadata is `site_meta` | Rebuildable full projection; source fingerprint/version gate exists | Internal/public read projection; readiness fails when fingerprint/version/refresh marker mismatch |
| MKT-HIST-01 | Daily price history | TSETMC source; Market Data Service owns read contract, upstream owns source | SQLite `trading_days`; code reads `date`, `p_first`, `p_max`, `p_min`, `p_closing`, `volume` | `date`; actual earliest/latest dates and sessions unknown | Live rows per instrument unknown | Read path supports date bounds and bounded limit; source ingestion incrementality unverified | Public market data projection; close-price fallback is used for missing open/high/low values |
| OWN-RAW-01 | Raw shareholder holdings | Upstream collector/pipeline | SQLite `shareholder_holdings`; code references `id_scheme`, `shareholder_id`, `ins_code`, `date`, `shares`, reported/calculated percentages and change/valuation fields | Observation date; actual coverage unknown | Live rows and symbols unknown | Requires upstream update/replay evidence | Internal/restricted; identity is not a single global ID |
| OWN-REF-01 | Shareholder identity cross-reference | Upstream identity resolver / Ownership domain contract | SQLite `shareholder_id_xref`; key semantics include source scheme + source ID and canonical scheme + canonical ID; status values include `verified_same_source_row`, `inferred_exact_match` | Mapping validity/history not measured | Row count unknown | Rebuild/reconciliation behavior not verified in this phase | Internal; preserve scheme-qualified identity; never merge by display name |
| OWN-REF-02 | Shareholder registry | Upstream collector/pipeline | SQLite `shareholders`; identity key is `(id_scheme, shareholder_id)`; name/type fields consumed by code | First/last seen fields are materialized in Sidecar; source coverage unknown | Row count unknown | Upstream refresh behavior not verified | Internal; personal/identifying data must not be copied into public reports |
| OWN-PROJ-01 | Latest holder and ownership projection | Refresh worker / Sidecar projection pipeline | `site_holder_latest`, `site_holder_names`, `site_investors`, `site_symbol_holdings`, `site_excluded_holder_rows` | Latest observed date and first/last seen fields; live ranges unknown | Live row counts unknown | Rebuildable full refresh; streaming insert helper batches 20,000 rows | Read-only to Market/Ownership APIs; refresh worker is sole writer |
| OWN-PROJ-02 | Historical shareholder ledger | Refresh worker / Sidecar projection pipeline | `site_holder_history`; DDL includes identity scheme, holder ID, instrument, date, shares, reported ownership, price/valuation, changes, corporate action and source metadata fields | `date`, optional Jalali date; actual earliest/latest unknown | Row count unknown | Rebuilt from source holdings; incremental append/replay not established | Internal projection; source lineage fields are partly retained |
| OWN-PROJ-03 | Daily resolved company ownership | Refresh worker / Sidecar projection pipeline | `site_company_daily_dedup`; primary key `(ins_code,date)`; stores resolved/raw counts, shares, percentages, unresolved counts and quality status | `date`; actual coverage unknown | Row count unknown | Full refresh evidenced; targeted date partition rebuild not evidenced | Internal; unresolved/review states must not be hidden or clamped |
| MKT-EVENT-01 | Corporate actions | Upstream source; consumed by Ownership/Portfolio domain | Code and Sidecar reference corporate action data and `site_corp_action_counts`; source schema details not fully verified | Event date and action date fields appear in historical ledger | Count and coverage unknown | Backfill/replay contract unknown | Internal source / derived count projection |
| REF-SEC-01 | Instrument-sector registry | TSETMC Instrument Identity endpoint; committed artifact owner is repository/deployment pipeline | `data/instrument_sectors.json` and duplicate `docs/data/instrument_sectors.json`; fields `ins_code`, `cSecVal`, `lSecVal`, `cSoSecVal`, `lSoSecVal`, symbol | Snapshot generated at `2026-11-24T17:17:58.695358+00:00`; not a historical membership series | **724 instruments, 47 distinct cSecVal codes, 105 distinct cSoSecVal codes** | Static snapshot; automated refresh not verified | Public/static; codes are official source classification, not a time-varying membership history |
| REF-SEC-02 | Dashboard sector presentation categories | Repository-maintained static JSON | `data/dashboard_sector_categories.json` (duplicate in `docs/data`); schema v1 | No temporal field | Categories array is empty; official group/subsector maps are empty | Manual artifact only | Public/static; cannot yet be used as a populated dashboard category mapping |
| INVESTOR-FIXTURE-01 | Investor preview Excel workbooks | User/repository-provided sample workbook artifacts | `docs/data/workbooks/*.xlsx`; README describes 14 per-symbol workbooks | Workbook date coverage not inspected in this Phase 0 audit | **14 files, 1,127,757 bytes total** | Static committed examples; not a pipeline source registry | Public repository artifacts; not the 47-file approved regression fixture |
| INVESTOR-FIXTURE-02 | Approved 47-workbook regression fixture | Curated external fixture repository referenced by project instructions | Not present as a 47-file set in this repository tree | Not measured here | Not downloaded or processed | Fixture must be consumed only in the explicitly approved test workflow | Do not process the separate 355-object source repository wholesale |
| IDENTITY-DB-01 | Users, credentials, sessions, roles, permissions, OTP/MFA and legal evidence | Identity Service | Dedicated PostgreSQL; schema migrations under `identity_service/schema/` | Created/updated/expiry timestamps; coverage unknown | Database/table counts unknown | Service APIs and migrations; event/change capture beyond service contracts not established | Restricted/private; Identity Service only writes |
| COMMERCE-DB-01 | Plans, orders, payment events, subscriptions, wallet ledger, withdrawals/referrals | Commerce Service | Dedicated PostgreSQL; `commerce_service/schema/` and wallet/payment modules | Transaction and lifecycle timestamps; coverage unknown | Counts unknown | Transactional service writes; incremental export contract unknown | Restricted/private; Commerce Service only writes |
| SAAS-DB-01 | SaaS Core composition, account preferences, support and remaining SaaS-owned state | SaaS Core | Dedicated PostgreSQL; `saas_core/schema/` | Created/updated timestamps; coverage unknown | Counts unknown | Service-owned transactional records | Restricted/private; not source of truth for extracted domains |
| ANALYTICS-DB-01 | Consent, consent history, minimized user/session events, rate-limit and audit state | Product Analytics Service | Dedicated PostgreSQL; `analytics_service/schema/` | Event/consent/ingestion timestamps; retention policy configured | Counts unknown | Append/retention workers exist; exact source replay semantics unknown | Restricted; consent and retention govern collection |
| CRM-DB-01 | Customer projections, lifecycle, staff assignment, interactions, follow-ups and audit | CRM Service | Dedicated PostgreSQL; `crm_service/schema/` | Interaction/follow-up timestamps; coverage unknown | Counts unknown | API writes and migration lifecycle; event export not verified | Restricted/private; CRM Service only writes |
| NOTIFY-DB-01 | In-app inbox, channel preferences, idempotency, attempts, retry/dead-letter and audit | Notification Service | Dedicated PostgreSQL; `notification_service/schema/` | Delivery attempt and creation timestamps; coverage unknown | Counts unknown | Notification worker and retry/dead-letter state exist | Restricted/private; Notification Service only writes |

## 3. Instrument universe reconciliation

- The committed sector registry contains 724 instrument records.
- It contains 47 distinct top-level official sector codes (`cSecVal`) and 105 distinct subgroup codes (`cSoSecVal`).
- This is a static reference snapshot generated on 2026-11-24, not a live count of currently tradable instruments.
- The market source DB and Sidecar live counts were not available, so no reconciliation can be made between static registry, `companies`, `equity_universe`, `company_daily` and `site_watch`.
- Active/inactive/delisted status and historical sector membership are not established by this static JSON alone.

## 4. Provenance observations

- The sector registry identifies TSETMC's Instrument Identity endpoint as its source and includes a generation timestamp.
- Market Data and Ownership read from the upstream holdings SQLite source and the Sidecar projection.
- Sidecar metadata includes `last_refresh`, `sidecar_version`, `ownership_resolver_schema` and `db_fingerprint`.
- The current source fingerprint is file size + integer mtime, not a cryptographic content hash. It detects many file changes but is not a durable content identity or full source-version lineage.
- The Sidecar historical ledger retains source endpoint and source change metadata columns where source fields exist.
- PostgreSQL service schemas and API ownership are separated; cross-service records use stable identifiers/API contracts rather than cross-database foreign keys.

## 5. Unknowns requiring Phase 0 completion

1. Live source and Sidecar paths, actual database files, table schemas and indexes.
2. Actual row counts, database sizes, table sizes and growth rates.
3. Historical date coverage per instrument and per holder.
4. Trading-session gaps versus legitimate non-trading periods.
5. Active/inactive/delisted instrument distribution and market/exchange counts.
6. Source observation completeness, duplicate rates and late-arrival rates.
7. Actual freshness and update cadence from runtime metadata/logs.
8. Actual PostgreSQL database names, roles, permissions, sizes and backup/restore evidence.
9. Whether corporate actions are complete enough to reconstruct historical ownership/price adjustments.
10. Whether source snapshots can be replayed deterministically with current parser/resolver versions.
