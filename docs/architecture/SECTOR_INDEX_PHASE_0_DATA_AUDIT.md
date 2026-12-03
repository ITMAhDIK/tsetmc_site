# Phase 0 — Sector Index Engine: Data Audit & Architecture Discovery

**Repository:** \`ITMAhDIK/tsetmc_site\`  
**Branch:** \`fix/backend-stabilization\`  
**Audit snapshot:** 2026-12-03  
**Status:** **PARTIAL / BLOCKED — not approved to start Phase 1**

## Executive finding

The repository contains a usable daily closing-price source and some dated issued-share observations, but the currently inspected source code does **not** establish complete historical issued-share coverage, a validated cash-dividend ledger, historical constituent membership, or a full market-universe reconciliation. The 724-row sector registry is a current identity snapshot, not proof of full market coverage.

No index calculator, schema migration, production deployment, merge, or source-database write was performed. The source and Sidecar paths recorded in the latest project audit are:
- Source: \`E:\\tsetmc_holdings\\data\\tsetmc_holdings.sqlite\` (last recorded size 410,083,328 bytes).
- Sidecar: \`D:\\tsetmc_site\\site_data.sqlite\` (last recorded size approximately 11.0 GB).

These are previously recorded environment facts, **not databases opened or re-measured during this GitHub audit**. This execution environment has repository access but does not have the SQLite files mounted. Therefore actual table row counts, date ranges, missing rates and live-universe reconciliation remain unverified. Do not interpret absence of those measurements as zero.

## 1. Repository and data-source inventory

| Data need | Verified repository evidence | What is actually known | Audit conclusion |
|---|---|---|---|
| Instrument master | \`companies\` table referenced by \`market_data_service/repository.py\` and \`tools/sync_instrument_sectors.py\` | \`ins_code\`, \`cisin\`, \`total_shares_current\`; symbol/name fields are referenced by refresh code | Current company master exists; exact live schema and counts need DB introspection |
| Market eligibility | \`equity_universe\` joined in \`server.py\` around the \`site_watch\` rebuild | \`ins_code\`, \`market\` are referenced; \`IFB_BASE\` is mapped to dashboard display market \`IFB\` | Best known candidate for the authoritative ordinary-equity universe; must inspect exact rows and market values |
| Group identity | \`tools/sync_instrument_sectors.py\`; \`data/instrument_sectors.json\` | TSETMC \`GetInstrumentIdentity\` supplies \`cSecVal\`, \`lSecVal\`, \`cSoSecVal\`, \`lSoSecVal\` | Current classification only; no effective-date history in the registry |
| Daily prices | \`trading_days\` read by \`market_data_service/repository.py\` and \`site_api/market_service.py\` | \`ins_code,date,p_first,p_max,p_min,p_closing,volume\` | Daily OHLCV is a real source; \`p_closing\` is used as the close. Adjusted/unadjusted semantics and full coverage still need measurement |
| Current issued shares | \`companies.total_shares_current\` | Current total shares are returned by Market Data instrument detail | Not a historical share-count series |
| Dated issued shares | \`company_daily.total_company_shares\` referenced by \`server.py\` refresh and history construction | The history projection prefers same-date \`company_daily\` values; conflicting values are nulled when MIN != MAX | Dated observations exist in the ownership pipeline, but cadence/coverage and suitability as a daily share-capital ledger are unproven |
| Corporate actions | \`corporate_actions\` referenced in \`server.py\` history join | Code references \`ins_code,date,effective_date,action_type,ratio\` | Event table exists in the source-code contract; completeness, event taxonomy, and whether it covers all capital changes are unverified |
| Cash dividends / DPS | No validated dividend table or DPS ingestion was identified in the inspected Market Data repository paths | No proven per-share cash dividend series or ex-date/payment-date ledger | **Blocker for total-return indices** until source is identified and validated |
| Suspensions/status | \`company_daily\`/ownership history has status-related derived fields; instrument status APIs are discoverable externally | No proven complete historical listing/suspension state table in the local repository contract | **Unverified** |
| Admission/removal | Current \`companies\` and \`equity_universe\` references only | No effective-dated membership ledger identified | **Blocker for survivorship-bias-free historical constituents** |
| Historical group changes | Current sector registry only | Registry has \`generated_at\`, no valid-from/valid-to fields | **Blocker for historically correct sector membership** |
| Official indices | TSETMC index endpoints documented in external endpoint references | \`GetIndexB1LastAll/All/1\` exposes current selected/industrial indices; \`GetIndexB2History/{code}\` exposes daily history | Good benchmark candidate; exact methodology must not be inferred from endpoint names alone |

### Concrete code references

- \`market_data_service/repository.py\`: read-only SQLite access; source table checks for \`companies\` and \`trading_days\`; current share count from \`companies.total_shares_current\`; daily prices from \`trading_days\`.
- \`market_data_service/README.md\`: Market Data service ownership and read-only source/Sidecar boundary.
- \`site_api/market_service.py\`: \`stock_prices()\` reads \`trading_days\`; \`stock_detail()\` reads \`companies.total_shares_current\` and \`company_daily\`.
- \`server.py\` around the Sidecar refresh: \`site_watch\` is built from latest \`company_daily\` rows, left-joined to \`companies\` and \`equity_universe\`. This is not a substitute for querying \`equity_universe\` directly.
- \`server.py\` history projection: \`company_daily.total_company_shares\` is joined by \`ins_code,date\`; \`corporate_actions\` is joined by \`ins_code\` and \`COALESCE(effective_date,date)\`.
- \`tools/sync_instrument_sectors.py\`: loads all non-empty \`companies.ins_code\` rows in read-only mode, then queries TSETMC identity endpoint; this is a classification sync, not a market-eligibility filter.
- \`docs/architecture/PHASE_3_MARKET_SERVICE.md\`: confirms Market Data is a separate read-only microservice; it reads the source DB and Sidecar but does not own or mutate either.

## 2. Sector registry and universe reconciliation

The checked-in \`data/instrument_sectors.json\` at this branch has:
- \`schema_version=1\`
- \`generated_at=2026-11-24T17:17:58.695358+00:00\`
- source \`https://cdn.tsetmc.com/api/Instrument/GetInstrumentIdentity\`
- 724 instrument records
- 47 distinct \`cSecVal\` values
- 0 missing values among these 724 for \`ins_code\`, \`symbol\`, \`cSecVal\`, \`lSecVal\`, \`cSoSecVal\`, \`lSoSecVal\`

This proves completeness **within the registry file only**. It does not prove that the file covers every eligible instrument. It also contains no market field, no effective dates and no instrument lifecycle status. Some records may be outside the ordinary-equity scope (for example, instrument suffix variants); they must be reconciled to \`equity_universe\`, not admitted or excluded by symbol heuristics.

The requested ordinary-equity scope recorded for this project is TSE, IFB and IFB_BASE; derivatives, funds, debt securities, commodities, rights and other non-ordinary instruments are outside the initial index universe unless explicitly approved later.

### Group catalogue (current registry snapshot)

| cSecVal | lSecVal |
|---|---|
| 01 | زراعت و خدمات وابسته |
| 10 | استخراج زغال سنگ |
| 11 | استخراج نفت گاز و خدمات جنبي جز اکتشاف |
| 13 | استخراج کانه هاي فلزي |
| 14 | استخراج ساير معادن |
| 17 | منسوجات |
| 20 | محصولات چوبي |
| 21 | محصولات كاغذي |
| 23 | فراورده هاي نفتي، كك و سوخت هسته اي |
| 25 | لاستيك و پلاستيك |
| 26 | توليد محصولات كامپيوتري الكترونيكي ونوري |
| 27 | فلزات اساسي |
| 28 | ساخت محصولات فلزي |
| 29 | ماشين آلات و تجهيزات |
| 31 | ماشين آلات و دستگاه‌هاي برقي |
| 32 | ساخت دستگاه‌ها و وسايل ارتباطي |
| 34 | خودرو و ساخت قطعات |
| 38 | قند و شكر |
| 39 | شرکتهاي چند رشته اي صنعتي |
| 40 | عرضه برق، گاز، بخاروآب گرم |
| 42 | محصولات غذايي و آشاميدني به جز قند و شكر |
| 43 | مواد و محصولات دارويي |
| 44 | محصولات شيميايي |
| 45 | پيمانكاري صنعتي |
| 46 | تجارت عمده فروشي به جز وسايل نقليه موتور |
| 47 | خرده فروشي،باستثناي وسايل نقليه موتوري |
| 49 | كاشي و سراميك |
| 53 | سيمان، آهك و گچ |
| 54 | ساير محصولات كاني غيرفلزي |
| 55 | هتل و رستوران |
| 56 | سرمايه گذاريها |
| 57 | بانكها و موسسات اعتباري |
| 58 | ساير واسطه گريهاي مالي |
| 60 | حمل ونقل، انبارداري و ارتباطات |
| 61 | حمل و نقل آبي |
| 64 | مخابرات |
| 66 | بيمه وصندوق بازنشستگي به جزتامين اجتماعي |
| 67 | فعاليتهاي كمكي به نهادهاي مالي واسط |
| 68 | صندوق سرمايه گذاري قابل معامله |
| 69 | اوراق تامين مالي |
| 70 | انبوه سازي، املاك و مستغلات |
| 71 | فعاليت مهندسي، تجزيه، تحليل و آزمايش فني |
| 72 | رايانه و فعاليت‌هاي وابسته به آن |
| 73 | اطلاعات و ارتباطات |
| 74 | خدمات فني و مهندسي |
| 84 | سلامت انسان و مددكاري اجتماعي |
| 90 | فعاليت هاي هنري، سرگرمي و خلاقانه |

### Required reconciliation, still pending

The source database was not available to this audit runner, so these must be measured by the read-only audit tool before Phase 0 can pass:
- distinct \`companies.ins_code\` count;
- distinct \`equity_universe.ins_code\` count and counts by exact \`market\` value;
- eligible TSE / IFB / IFB_BASE ordinary-equity count after validating universe semantics;
- registry-only and source-universe-only instrument IDs;
- missing/unknown sector assignments among eligible instruments;
- duplicate or conflicting instrument identities;
- number of symbols in each group and the full member list;
- symbols with prices but no current group mapping and symbols in the universe with no price history.

**Acceptance rule:** every source-universe instrument absent from the registry must remain in a reconciliation output with a reason/status. No silent exclusion.

## 3. Historical coverage matrix

| Requirement | Known local source | Verified fields | Coverage result | Reliability |
|---|---|---|---|---|
| Daily close | \`trading_days\` | \`date,ins_code,p_closing\` | Earliest/latest and missing rate not measured | Source-backed, semantics need price-adjustment validation |
| OHLCV | \`trading_days\` | \`p_first,p_max,p_min,p_closing,volume\` | Counts not measured | Suitable for price observations subject to bad/missing values |
| Current shares | \`companies\` | \`total_shares_current\` | Current row coverage not measured | Current snapshot only |
| Historical shares | \`company_daily\` | \`total_company_shares\` referenced by code | Date coverage not measured; ownership snapshot cadence may be sparse | Not yet approved as daily shares-outstanding series |
| Capital events | \`corporate_actions\` | \`action_type,date,effective_date,ratio\` referenced | Event counts/types not measured | Needs event-level reconciliation to issued-share deltas |
| Cash dividends | No validated local source identified | None proven | Unknown / missing until verified | Unavailable for total-return calculation |
| Trading status | No validated effective-dated local source identified | No complete status history proven | Unknown | Not approved |
| Listing/delisting | No validated effective-dated local source identified | None proven | Unknown | Not approved |
| Historical group membership | Current identity snapshot only | \`cSecVal,lSecVal\` | No valid-from/valid-to history proven | Not approved for historical backfill |

A daily price table alone does not establish adjusted price semantics. The code currently exposes \`p_closing\` as close. No local adjusted-close column was established in the inspected Market Data repository. External TSETMC chart endpoints document both adjusted and unadjusted history, but that is not proof that the local \`trading_days\` table stores adjusted prices.

## 4. Official-index benchmark discovery

The repository does not currently implement an official-index ingestion adapter. External endpoint references document:
- \`GET https://cdn.tsetmc.com/api/Index/GetIndexB1LastAll/All/1\` — current selected and industrial index values.
- \`GET https://cdn.tsetmc.com/api/Index/GetIndexB2History/{index_code}\` — daily history by official index code.

These are reverse-engineered endpoint references, not a methodology specification. Validate availability, schema stability, dates and rate limits against the live service before relying on them.

Comparison plan:
1. Capture official index code/name and daily values for selected main and industrial indices.
2. Align exact trading dates; never forward-fill a missing official observation as if traded.
3. Rebase both series to 1000 on the first common valid date.
4. Compare daily and cumulative returns, correlation, tracking error, and event-day residuals.
5. Explain differences caused by price-vs-total-return definition, constituent scope, free-float factors, shares-outstanding, corporate-action divisor adjustments and rebalancing.
6. Do not reverse-engineer or claim an exact official formula from correlation alone.

## 5. Proposed calculation definitions (not implemented)

For a price index with a divisor:
\`Index_t = AggregateMarketValue_t / Divisor_t\`

For a market-cap weighted return series:
\`R_t = sum_i(w_{i,t-1} * r_{i,t})\`, where weights are based on the approved share-count and price basis at t-1.

For equal-weight:
- set equal weights at the scheduled rebalance date;
- hold constituent shares/weights through the period using a transparent index-unit model;
- calculate daily return from each constituent total/price return;
- rebalance monthly initially, with quarterly sensitivity analysis.

The index divisor must be adjusted for non-market events so that a capital increase, new constituent, deletion or other non-price event does not create an artificial return. Market-cap and free-float variants must be separate definitions, not mixed silently.

Price and total-return indices must be separate. Total return requires a validated cash-dividend amount per share, ex-date, and an explicit reinvestment convention. A generic \`corporate_actions.ratio\` is not a dividend series.

## 6. Proposed data ownership and schema

Create an independent \`sector_index_service\` with its own derived-data SQLite store (or service-owned database consistent with the production deployment decision). It reads Market Data and validated corporate-action sources through read-only contracts. It must not write to the source market DB or Sidecar.

Proposed tables:
- \`sector_index_definition\`: \`index_id, group_code, index_variant, weighting_method, return_type, base_value, base_date, rebalance_frequency, methodology_version, active\`.
- \`sector_index_constituent\`: \`index_id, ins_code, valid_from, valid_to, inclusion_reason, exclusion_reason, source_snapshot_id\`.
- \`sector_index_daily_value\`: \`index_id, date, index_value, daily_return, aggregate_market_value, divisor, constituent_count, valid_constituent_count, quality_status\`.
- \`sector_index_corporate_action\`: \`event_id, ins_code, event_type, announcement_date, ex_date, effective_date, cash_per_share, share_ratio, source_ref, validation_status\`.
- \`sector_index_calculation_run\`: \`run_id, as_of_date, range_start, range_end, methodology_version, input_fingerprints, status, started_at, completed_at, error_summary\`.
- \`sector_index_checkpoint\`: \`run_id, index_id, last_completed_date, last_completed_ins_code, cursor_json, checksum\`.
- \`sector_index_validation_report\`: \`run_id, benchmark_code, common_dates, correlation, tracking_error, max_abs_return_gap, findings_json\`.

Use unique keys for idempotency, append-only calculation-run history, explicit methodology versions, deterministic input fingerprints, transactional batch writes through a single service-owned SQLite Writer, and resumable checkpoints. Historical rebuilds create a new run/version and never overwrite published history in place; promotion is an explicit controlled operation.

## 7. Proposed service architecture

\`sector_index_service/\`
- \`api.py\`: read-only query endpoints and admin-triggered rebuild requests (authorization required).
- \`runtime.py\`: config, lifecycle, readiness and dependencies.
- \`universe.py\`: validated ordinary-equity membership snapshots.
- \`constituents.py\`: effective-dated sector membership and lifecycle transitions.
- \`price_provider.py\`: Market Data read adapter.
- \`shares_provider.py\`: validated dated shares-outstanding adapter.
- \`corporate_actions_provider.py\`: dividend and capital-event adapter.
- \`calculator.py\`: deterministic index mathematics (future phase).
- \`divisor.py\`: corporate-action and constituent-change divisor policy.
- \`rebalance.py\`: equal-weight schedule and constituent treatment.
- \`repository.py\`: service-owned persistence.
- \`writer.py\`: serialized batched SQLite writer.
- \`worker.py\`: backfill/incremental orchestration.
- \`checkpoints.py\`: resume and checksum handling.
- \`benchmark.py\`: official-index comparison.
- \`schema/\`, \`tests/\`.

Ownership boundaries:
- Market Data remains owner of instrument master and daily prices.
- The collector/validated source remains owner of original share and event observations.
- Sector Index owns only definitions, constituent snapshots, calculations, checkpoints and validation outputs.
- Sidecar remains a rebuildable projection and is never used as the index engine's write store.

## 8. API proposal

- \`GET /healthz\`
- \`GET /readyz\`
- \`GET /api/v1/sector-indices\`
- \`GET /api/v1/sector-indices/{group_code}\`
- \`GET /api/v1/sector-indices/{group_code}/history?variant=&from=&to=\`
- \`GET /api/v1/sector-indices/{group_code}/constituents?as_of=\`
- \`GET /api/v1/sector-indices/{group_code}/performance?period=\`
- \`GET /api/v1/sector-indices/benchmarks\`
- restricted admin: \`POST /api/v1/admin/sector-indices/rebuild\`
- restricted admin: \`GET /api/v1/admin/sector-indices/runs/{run_id}\`

Public routes are GET-only. Rebuild routes must be authenticated, idempotent and audit-logged.

## 9. Backfill and daily calculation strategy

1. Audit and snapshot the eligible universe and current group identity.
2. Obtain historical membership or explicitly choose a start date after which membership can be proven; do not backfill earlier dates using today's group assignments.
3. Load prices in bounded date/instrument batches from Market Data.
4. Build validated dated shares-outstanding observations; do not silently substitute current shares for historical dates.
5. Validate corporate-action events and dividend ex-dates against source documents/official endpoints.
6. Build a deterministic daily calendar from actual trading sessions.
7. Backfill from the latest common valid start date per index, recording per-instrument exclusions and reasons.
8. Persist checkpoints/checksums per group/date and resume only when input fingerprints match.
9. Daily incremental run processes newly completed sessions and any late-arriving corrections; correction triggers a new versioned historical rebuild.
10. Publish only after quality gates and benchmark comparison; preserve all prior calculation runs.

## 10. Risk register

| Risk | Severity | Evidence / reason | Mitigation |
|---|---|---|---|
| 724 registry incomplete | Critical | No reconciliation against \`equity_universe\` measured | Reconcile all source IDs; report every mismatch |
| Current group used for past dates | Critical | Registry has one \`generated_at\`, no effective dates | Historical group-membership source or constrained start date |
| Historical shares sparse | Critical | \`company_daily\` is an ownership aggregate, not proven daily shares ledger | Measure cadence; validate against instrument history/share-change endpoints |
| Missing dividend ledger | Critical | No local DPS source proven | Ingest and validate DPS/cash dividends before total-return index |
| Adjusted/unadjusted close ambiguity | High | Local code exposes \`p_closing\`; adjusted semantics not established | Document price basis and corporate-action reconciliation |
| Suspended/delisted instruments lost | High | No lifecycle history proven; \`site_watch\` built from \`company_daily\` | Use full universe and effective-dated lifecycle data |
| Wrong scope (fund/debt/rights/etc.) | High | Registry includes several non-common instrument categories | Enforce eligibility from authoritative \`equity_universe\` with auditable exclusions |
| Duplicate listings/share lines | High | \`ins_code\` is listing identity; economic share-line equivalence needs evidence | Use verified instrument-family mapping; never symbol suffix heuristics |
| Corporate-action divisor discontinuity | High | Event coverage and taxonomy not audited | Golden event tests and source reconciliation |
| Late data corrections | Medium | No index-run/checkpoint ledger exists yet | Versioned runs and deterministic rebuilds |

## 11. Phase 1 implementation plan

Do not start until blockers below are closed or explicitly scoped out.

1. Complete live DB read-only audit with \`tools/audit_sector_index_readiness.py\`.
2. Produce full Universe reconciliation and per-group member CSV/JSON.
3. Establish authoritative price basis and trading calendar.
4. Establish daily historical shares source and completeness thresholds.
5. Establish validated capital-event and dividend event contracts.
6. Establish historical group membership policy and a defensible index inception date.
7. Approve index definitions: total vs free-float market cap; monthly vs quarterly equal-weight rebalance; price vs total return.
8. Create service schema and deterministic calculator only after data contracts are approved.

## 12. Explicit blockers

**Price index blockers**
- No live measurements yet for price history coverage, gaps, stale prices or market-wide trading calendar.
- No proof of historical group membership.
- No measured universe-to-registry reconciliation.
- Historical shares-outstanding is not yet proven complete at daily frequency.

**Total-return blockers**
- All price-index blockers, plus no validated cash-dividend/DPS history with ex-dates and reinvestment convention.
- No complete corporate-action event audit or proof that event ratios reconcile to shares outstanding.

**Production/reliability blockers**
- The actual source SQLite file and Sidecar were not mounted in this audit run. This report must not be treated as a completed live-database audit.

## 13. Test and execution status

Added \`tools/audit_sector_index_readiness.py\`, which:
- opens the supplied SQLite source with \`mode=ro\` and \`PRAGMA query_only=ON\`;
- introspects actual table/column names before issuing field-specific queries;
- reports row counts/date ranges only for columns actually present;
- reconciles registry IDs against \`companies\` and \`equity_universe\` when their ID columns exist;
- does not infer eligibility or treat missing tables/fields as available.

Unit tests use temporary synthetic SQLite files only. They validate read-only behavior, registry reconciliation and explicit missing-table reporting. They do **not** substitute for running the audit on the actual source database.

Live database audit: **NOT RUN — source DB unavailable in this execution environment.**  
Index calculator: **NOT IMPLEMENTED (as required for Phase 0).**  
Merge/deployment/production DB writes: **NONE.**

## Sources and references

Repository:
- \`market_data_service/repository.py\`
- \`market_data_service/README.md\`
- \`site_api/market_service.py\`
- \`server.py\` (Sidecar refresh and history projection)
- \`tools/sync_instrument_sectors.py\`
- \`data/instrument_sectors.json\`
- \`docs/architecture/PHASE_3_MARKET_SERVICE.md\`

External TSETMC endpoint discovery (third-party reverse-engineered references; validate live before use):
- \`https://github.com/BabakEslami/tse-market-data/blob/main/ENDPOINTS.md\`
- \`https://github.com/amirziveh/tsetmc-skill/blob/master/references/api-endpoints.md\`
