# Phase 0 — Data Quality Report

**Repository:** `ITMAhDIK/tsetmc_site`  
**Branch:** `Data_Pipeline`  
**Audit date:** 2026-12-06  
**Status:** Partial repository-level assessment; live-data profiling blocked.

## 1. Assessment method

The nine requested dimensions are completeness, uniqueness, validity, consistency, referential integrity, timeliness, historical continuity, source traceability and reproducibility.

The repository exposes several validation mechanisms and projection quality fields. However, no live holdings DB, Sidecar or PostgreSQL connection was available. Therefore this report does not claim null percentages, duplicate counts, orphan counts, stale-row counts or historical gap rates.

## 2. Evidence-based observations

| Dimension | Dataset / component | What the code supports | What was not measured |
|---|---|---|---|
| Completeness | Market source / Sidecar | Market Data readiness checks required source tables, `site_watch`, completed refresh, expected Sidecar version and source fingerprint | Actual missing symbols, null OHLCV, missing dates and field null percentages |
| Uniqueness | Instrument registry | Static registry keys instruments by `ins_code` in JSON object; Sidecar `site_watch` primary key is `ins_code` | Duplicate instrument IDs in live DB and symbol collisions |
| Uniqueness | Shareholder identity | Source identity is scheme-qualified; xref uses source scheme/ID and canonical scheme/ID | Duplicate source identity keys, conflicting mappings and global cross-scheme collision rates |
| Validity | Market dates | Market Data validates Gregorian date inputs and rejects Jalali years masquerading as Gregorian ISO dates | Invalid stored source dates and impossible date ranges |
| Validity | Ownership values | Ownership service computes resolved percentages and preserves raw values/status rather than clamping totals | Negative/impossible shares, invalid percentages, numeric overflow and non-finite source values in live data |
| Consistency | Ownership resolution | Resolver uses verified/inferred xref links; names are not identity proof; unresolved groups remain explicit | Actual disagreement rates across ID schemes and endpoint snapshots |
| Referential integrity | Market source | Code joins `company_daily`, `companies` and `equity_universe`; Ownership joins holdings to shareholder registry | Orphan `ins_code`, missing shareholder registry references and dangling xref rows |
| Timeliness | Sidecar | Readiness checks last refresh marker, version and source file fingerprint | Actual refresh age, ingestion delay, market close freshness and PostgreSQL event delay |
| Historical continuity | Holder history | Sidecar schema supports dated observations and trading-day gap/corporate-action metadata | Per-instrument date continuity, expected sessions, late-arriving rows and missing history |
| Source traceability | Raw observations | Optional `source_observations` is used for repeated/mirrored endpoint detection; Sidecar history carries endpoint/change fields | Whether table exists in production, completeness of raw payload retention and lineage coverage |
| Reproducibility | Sidecar rebuild | Refresh rebuilds projections from source and records layout/resolver versions and fingerprint | Deterministic equality across repeated rebuilds and parser/code revision lineage |

## 3. Quantitative measurements available from committed artifacts

| Measurement | Result | Interpretation |
|---|---:|---|
| Repository tree entries | 422 | Git tree at starting commit; 359 files and 63 directories |
| Static instrument-sector registry | 724 instruments | Snapshot only; not live tradable universe |
| Top-level official sector codes | 47 | Distinct `cSecVal` values in static snapshot |
| Official subgroup codes | 105 | Distinct `cSoSecVal` values in static snapshot |
| Registry generation timestamp | 2026-11-24 17:17:58 UTC | Snapshot is 12 days old on audit date; freshness policy not specified |
| Preview Excel workbooks in repository | 14 | Repository README explicitly describes 14 per-symbol preview workbooks |
| Total committed workbook bytes | 1,127,757 | Git object sizes; not expanded/uncompressed workbook size |
| Dashboard presentation categories | 0 | `categories` array is empty; official group/subsector mapping objects are empty |
| Tracked SQLite / DB / Parquet files | 0 | No live database file is included in this repository tree |

These are repository artifact measurements only; they are not measurements of production datasets.

## 4. Findings

### F0-DQ-001 — Live source quality is not measurable from repository access

- **Severity:** HIGH
- **Dataset:** TSETMC holdings SQLite and Sidecar
- **Description:** The actual source and projection databases are external mounts. No row-level or catalog query was possible.
- **Evidence:** `MARKET_SOURCE_DB_PATH` is an external Compose variable; `.env.market.example` points to `/srv/tloomberg/source/tsetmc_holdings.sqlite`; no DB file is tracked.
- **Reproduction:** Inspect the recursive Git tree for `.sqlite`, `.sqlite3`, `.db` and `.parquet`; inspect production Compose source mount.
- **Impact:** Completeness, uniqueness, referential integrity, historical coverage and freshness remain unverified.
- **Resolution:** Run the read-only audit against a protected production snapshot or staging copy; record schema, aggregate counts and checksums without exporting personal records.
- **Target phase:** Phase 0 gate.

### F0-DQ-002 — Static sector presentation mapping is empty

- **Severity:** MEDIUM
- **Dataset:** `data/dashboard_sector_categories.json`
- **Description:** Schema v1 currently has an empty categories array and empty official group/subsector mappings.
- **Evidence:** Committed JSON content inspected on `Data_Pipeline`.
- **Impact:** Consumers cannot rely on this file for a populated presentation category taxonomy; official codes remain the only populated classification keys in the instrument registry.
- **Resolution:** Assign a reviewed owner and mapping workflow; do not infer official group membership from presentation labels.
- **Target phase:** Phase 1 contract / later serving integration as appropriate.

### F0-DQ-003 — Static sector registry has no verified refresh/freshness process

- **Severity:** MEDIUM
- **Dataset:** `data/instrument_sectors.json`
- **Description:** Registry records a TSETMC source and a generation timestamp of 2026-11-24; no scheduled refresh or freshness gate was verified.
- **Evidence:** Static JSON metadata and repository tree.
- **Impact:** The 724 instruments and sector membership snapshot may drift from current instrument universe; historical membership cannot be reconstructed from a single snapshot.
- **Resolution:** Define refresh cadence, content hash, schema version, diff report and point-in-time membership source before using it as historical truth.
- **Target phase:** Phase 1 data contracts; ingestion work in Phase 2.

### F0-DQ-004 — Source fingerprint is metadata-based, not content-addressed

- **Severity:** MEDIUM
- **Dataset:** Sidecar source readiness / refresh
- **Description:** Current code derives `db_fingerprint` from source file size and integer modification time.
- **Evidence:** `server.py` refresh logic and `market_data_service/repository.py` readiness check.
- **Impact:** A content change that preserves size and timestamp could evade this freshness check; the value is not a cryptographic lineage identifier.
- **Resolution:** In a later approved design, distinguish cheap freshness probe from durable content/version identity; avoid a costly full-file hash on every API request.
- **Target phase:** Phase 1/2 architecture contract and implementation.

### F0-DQ-005 — Static registry is duplicated in two repository paths

- **Severity:** LOW
- **Dataset:** Sector registry and dashboard categories
- **Description:** Identical blobs exist under `data/` and `docs/data/`.
- **Evidence:** Both instrument registry paths share the same Git blob SHA; category JSON paths also share the same blob SHA.
- **Impact:** Future edits could cause drift or ambiguous ownership.
- **Resolution:** Declare one canonical source path and make the other a generated/published copy through a documented build step; do not delete either in Phase 0 without approval.
- **Target phase:** Phase 1 contract / documentation.

### F0-DQ-006 — Ownership history quality is represented but not measured

- **Severity:** HIGH
- **Dataset:** Shareholder observations and ownership projections
- **Description:** The code has explicit raw/resolved percentages, unresolved counts, quality statuses, source exclusions and corporate-action metadata; no live rates were measured.
- **Evidence:** `site_company_daily_dedup`, `site_excluded_holder_rows`, `site_holder_history` schemas and `resolve_date_rows` implementation.
- **Impact:** Investor-network and portfolio analytics cannot be approved on code presence alone; the live history may contain unquantified, unresolved or missing observations.
- **Resolution:** Profile a protected DB snapshot by date/instrument and ID scheme; report aggregate status distributions and continuity without exposing holder records.
- **Target phase:** Phase 0 gate, then Phase 1 contracts.

## 5. Quality controls already present in code

- Market Data API uses SQLite URI `mode=ro` and `PRAGMA query_only=ON`.
- Market Data readiness requires `companies` and `trading_days`, a `site_watch` projection, `last_refresh`, expected Sidecar version and source fingerprint match.
- Ownership API requires expected source and Sidecar tables, current projection schema and completed refresh.
- Ownership resolver uses scheme-qualified identity keys and only collapses links supported by verified/inferred evidence; names are consistency/display fields, not identity proof.
- Refresh logic removes the readiness marker before rebuilding and writes completion metadata only after the refresh path completes.
- Duplicate/mirrored endpoint rows are excluded only under explicit source-evidence rules; the source DB remains read-only.

These controls are implementation evidence, not proof that the production datasets pass them.

## 6. Required profiling before acceptance

1. Null-rate report for critical columns by dataset/table.
2. Duplicate primary/composite key checks.
3. Orphan and dangling-reference checks across source tables.
4. OHLC and non-negative quantity/volume validity checks.
5. Distinguish market holidays/inactive instruments from missing trading sessions.
6. Historical min/max and per-instrument coverage percentiles.
7. Ownership identity-status, unresolved, unquantified and excluded-row distributions.
8. Late-arrival and source-ingestion delay distribution.
9. Refresh age and fingerprint/version consistency.
10. Rebuild reproducibility checks against a disposable copy.
