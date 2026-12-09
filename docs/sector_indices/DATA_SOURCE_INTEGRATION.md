# Sector Index Data Source Integration — Contract v1.0

## Purpose and ownership

This document defines the boundary between:

- Source repository: ITMAhDIK/tsetmc_holders, responsible for TSETMC/CODAL acquisition, canonical market-source persistence, and a read-only, versioned export.
- Index repository: ITMAhDIK/tsetmc_site, responsible for historical membership, index methodology, event interpretation, index persistence, APIs, validation, and dashboard publication.

The export does not introduce another collector. It only reads already-persisted records. The staging adapter does not publish rows into the operational Site Sidecar and does not calculate or publish an index.

## Bundle contract

Contract version: **1.0**

Format: UTF-8 CSV compressed with gzip, plus JSON quality reports and SHA-256 checksums. The implementation uses the Python standard library and does not add a Parquet runtime dependency. Numeric values are transferred as text; NULL is represented as an empty CSV field. Dates are Gregorian ISO YYYY-MM-DD, with the original Jalali price date retained where available.

Bundle datasets:

| Export dataset | Source in tsetmc_holders | Site staging destination |
|---|---|---|
| universe | equity_universe joined to companies and current classification | equity_universe, companies |
| classifications | instrument_classifications | instrument_classifications |
| unresolved_classification | Eligible ordinary equities without a nonempty current c_sec_val | sector_index_source_unresolved_classification |
| prices | trading_days | trading_days |
| shares | company_share_counts | sector_index_source_share_counts |
| shares_asof | Latest dated observed shares on/before each selected price date | sector_index_source_share_asof; observed rows additionally project to company_daily |
| corporate_actions | corporate_actions | sector_index_source_corporate_actions |
| price_adjustments | price_adjustment_observations plus separately stored legacy evidence if applicable | sector_index_source_price_adjustments |
| dividend_notices | dividend_notices | sector_index_source_dividend_notices |
| quality | data_gaps | sector_index_source_data_gaps |
| coverage | collection_coverage | sector_index_source_collection_coverage |
| reconciliation | Export-time universe/coverage aggregate | JSON retained in sector_index_import_meta |

The manifest includes contract version, source commit where available, a logical snapshot identity, schema hash and SQLite user_version, query parameters, instrument/group counts, per-file row/unique-key/duplicate counts, checksums, date and numeric handling, price-unit declaration, currency declaration, and verification limitations. It contains no absolute source database path, username, password, token or connection string.

The snapshot identity is a lineage token based on the snapshot file metadata and schema/page metadata. It is not a cryptographic digest of every source row; each exported file has its own SHA-256.

## Universe selection and identity

The universe file retains every stored equity_universe row, including eligible, excluded and review decisions. It is not silently narrowed to the index population.

The default index input universe is exactly:

- decision = eligible
- kind = ordinary_equity
- market IN (TSE, IFB, IFB_BASE)

Time-series and per-instrument evidence datasets use that selected ins_code set. Optional group filtering uses the exact current instrument_classifications.c_sec_val by ins_code. Optional instrument filtering also uses exact ins_code. Ticker matching is never a join key.

classifications is a separate current classification snapshot and unresolved_classification is an exact ID-level register. Neither dataset asserts historical group membership. The adapter imports these fields into a staging universe for current group lookups only.

## Price mapping

Source: trading_days.

The export preserves p_closing, p_last, p_first, p_min, p_max, p_yesterday, trades, volume, value, exchange trading-day flag, Jalali date, URL and retrieval timestamp. It labels a zero-trade row with a non-NULL reference close as no_trade_reference. A missing row is not inferred to be a holiday, suspension, delisting, pre-listing or no-trade event.

Site staging maps the raw fields to the existing trading_days column contract. p_closing remains the raw, unadjusted source close.

Price units are declared as the native TSETMC source scale, preserved without conversion. The source repository currently converts non-integral Decimal values to Python float in utils.numbers.db_num() before SQLite persistence. Export does not add further rounding but cannot restore precision already lost upstream.

The source database does not independently certify the currency of all price/value fields in this task. Manifest unit_verification_status is unverified. The staging import records price_currency_verified=false; this status is not a production methodology approval.

## Point-in-time issued shares

Source of truth: company_share_counts, not companies.total_shares_current, and not a blind forward-fill from the derived ownership company_daily table.

The shares dataset preserves the source observation date, count, basis, data-available flag, source and provenance.

| Source state | Export state | Eligible to create company_daily? |
|---|---|---|
| dated_instrument_history, available, positive count | observed | Only via a matching observed_asof row |
| bracketed_equal_samples | bracketed_equal_samples | No |
| unavailable or data_available=0 | unavailable | No |
| Other/unknown basis | unknown | No |
| No eligible observation on/before the price date | missing_asof in the as-of dataset | No |

The shares_asof dataset contains one row for every selected price row. It includes the requested price date, the actual source observation date, the last-known positive directly observed share count, age in instrument trading sessions, basis, source URL and retrieval timestamp.

Only a positive dated_instrument_history observation is projected to staging company_daily. The source observation date and session age are retained in that table. No age threshold has been invented; methodology owners must decide whether a stale observed denominator is acceptable. A missing observation remains missing, not zero and not current shares.

## Events and dividends: evidence is not certification

### Corporate actions

Rows from corporate_actions are copied into a source-evidence table, with raw event type, endpoint/category, dates, old/new share counts, reported ratio, source URL, verification label and notes.

A generic capital_increase remains a generic source event. It is not converted into a bonus issue, rights issue, stock split, or verified divisor adjustment. Share-count-derived changes and feed records remain distinguishable. The Site staging schema intentionally does not create sector_index_events from these rows.

### Price adjustments

price_adjustment_observations is a separate raw dataset. An adjusted/unadjusted close pair and corporate type code are not, on their own, verified event economics and are not automatically a cash dividend.

The Site staging schema stores these rows separately and does not create canonical corporate-action events from them.

### CODAL dividends

dividend_notices are notice-discovery/evidence records. They are not imported into cash_dividends or dividends. A discovered DPS with missing Ex-date or verification_status=notice_discovered cannot enter Total Return. Ex-date is never inferred from assembly date, payment date or price-adjustment ratio.

The source collector's existing limitations remain: CODAL search is not a documented stable API, page retrieval is capped at 50 pages per instrument per invocation, the subject query is limited, only supported modern HTML Excel layouts are parsed, and historical dividend coverage is not certified by a completed search.

## Staging adapter

Import entry point:

    from sector_index_service.adapters.export_contract_adapter import inspect_export_bundle, stage_export_bundle

    report = inspect_export_bundle("/safe/export/v1")
    staged = stage_export_bundle(
        "/safe/export/v1",
        "/safe/staging/sector-index-staging.sqlite",
    )

The staging path must be explicit, new and separate from the operational Sidecar. The adapter:

1. Requires contract v1.0, required manifest metadata and origin lineage from the scoped snapshot helper; arbitrary manually copied or unscoped databases are rejected.
2. Verifies SHA-256 for every declared file and manifest.
3. Rejects path traversal, schema/column mismatch, row-count mismatch and invalid numeric/date/ID values.
4. Validates observed and sampled share bases separately.
5. Validates point-in-time share age, source date and missing-as-of semantics.
6. Requires manifest duplicate counts to be zero.
7. Enforces unique keys through staging SQLite primary keys; duplicate/conflicting rows abort the import and the temporary staging file is removed.
8. Stores source-evidence datasets in separate sector_index_source_* tables.
9. Creates engine-facing company_daily rows only for valid observed_asof rows.
10. Runs PRAGMA integrity_check against the staging DB and publishes the staging file only after the complete import passes.

The adapter refuses existing target DB files. It has no code path to open or replace the operational Site Sidecar. An incremental delta bundle is not accepted as a full staging import; a base/delta reconciliation process would require a separately reviewed contract.

## Explicit non-mappings and publication gates

The following are intentionally not created by this adapter:

- sector_index_constituents: no verified effective-dated historical membership was included.
- sector_index_events: raw event evidence is not automatically certified event economics.
- cash_dividends / dividends: CODAL notices are not verified cash-dividend events.
- Published sector index series or API read models.

The existing Site calculation adapter may read current classification and will label the membership basis current_snapshot when no valid effective-dated membership table exists. This is not a survivorship-bias-free historical series. Total Return remains blocked without verified Ex-date, DPS, source evidence and a documented reinvestment convention. Official benchmark comparison remains blocked pending documented methodology alignment and archived reference data.

## Snapshot consistency and operational guard

The holder repository includes tools/create_sector_index_snapshot.py. It copies only the tables/rows needed for this export into a new, small scoped SQLite snapshot under a single read transaction. It does not copy the entire source database, shareholder histories or HTTP cache. Before the read-only connection is opened, it requires pre-existing readable -wal and -shm sidecars; it refuses to create or repair source-side sidecar files. It monitors elapsed read time and source WAL growth, refuses to overwrite, requires a free-space floor, stores origin lineage metadata inside the snapshot, and checks the new snapshot's integrity before publishing it.

A scoped read transaction can still delay WAL checkpoint progress while it runs. Production use is blocked until the operator verifies active paths, disk capacity, live load, concurrent writers and WAL size, and selects conservative time/WAL caps for an off-peak run. No live snapshot was produced in this integration session.

## Verification scope

Synthetic tests exercise manifest parsing, checksums, staging, point-in-time shares, current classification, unresolved classification, evidence separation, source non-modification, duplicate-key rejection and the existing Site SQLite read adapter. These tests are fixtures, not production-data coverage. The current owner-authorized workbook selection is exactly 47 files. The former 48-file manifest and the 249-workbook full-corpus workflow are outside current acceptance; full-corpus workflows are manual-dispatch only. These workbook tests do not establish production coverage.


## Live audit runbook

The source repository's dedicated read-only auditor is available on branch
\`feature/sector-index-export-integration\` at:

\`tools/sector_index_live_source_audit.py\`

It accepts an explicit SQLite filename and opens it with \`mode=ro\` plus
\`PRAGMA query_only=ON\`. It inspects schemas, indexes, logical-key duplicates,
selected null/numeric/date anomalies, row counts and universe reconciliation.
Full \`integrity_check\` is opt-in because it scans the entire database.

Run it against the active source database and the active Sidecar separately,
only after verifying the actual host paths from the running container mounts.
Do not infer active paths from .env examples or filenames. The source-side
snapshot helper separately requires readable WAL and SHM files, enforces a
minimum free-space floor, a maximum read duration and maximum WAL growth, and
writes only to a new scoped snapshot file.

No production source audit or scoped snapshot has been run as part of this
code-only integration session. The historical paths and row counts in
\`DATA_SOURCE_INTEGRATION_AUDIT.md\` remain prior-report evidence, not current
live measurements. See that report for the remaining blocked runtime checks.


## Current remediation additions (2026-12-09)

- Site now provides `tools/sector_index_runtime_database_identity.py` for read-only host/container path, device/inode, mountinfo, WAL/SHM and visible process-argument reporting. It requires explicit database paths and never dumps secrets.
- Site now provides `tools/stage_sector_index_export.py` to stage a verified full bundle into a new path while checking the explicitly supplied active Sidecar device/inode before and after the import. It does not write to the Sidecar.
- Site now provides `tools/sector_index_staging_readiness.py` for a read-only per-group/per-series readiness report from that isolated staged database.
- Site HTTP Sector Index GET routes use a dedicated `mode=ro` / `query_only=ON` connection. They do not call the general write-capable Sidecar initializer; a missing read model returns 503.
- API/read model now distinguishes `verified`, `provisional`, `blocked`, `unavailable`, and `pending_methodology_alignment`. Legacy `active` rows without explicit evidence are treated as provisional.
- Price Return availability is separate from Total Return. Only an explicit, group/period-completeness certification together with valid, verified effective/ex-date dividend evidence permits Total Return input status. A generic event date is not an Ex-date.
- The exact 47-file sample is pinned by the Phase 1–3 JSON manifest and matching Phase 0 TSV. The old extra 48th workbook is removed; 249-workbook workflows no longer run on every push.

These additions are repository implementation only until current CI passes and the owner supplies production identity/source/staging reports.
