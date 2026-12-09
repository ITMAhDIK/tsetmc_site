# Sector Index Production Readiness Gates

**Status date:** 2026-12-10  
**Publication rule:** readiness is assigned per group, per series and per date range. There is no single green flag for all four series.

## 1. Allowed status values

| Status | Meaning |
|---|---|
| verified | All required input, methodology, audit and validation gates for this series/date range have passed with retained evidence. |
| provisional | A controlled calculation is possible, but one or more material production/data/methodology gates remain open. Must be labelled provisional in API/UI. |
| blocked | Required data or methodology evidence is absent or failed. Do not expose a value as a usable series. |
| unavailable | No usable series or eligible observations exist for the group/date range. |
| pending_methodology_alignment | Numerical comparison or benchmark-dependent analytics are withheld until definitions are aligned. |

Legacy status active is not an acceptance state. The read API treats historical active rows without explicit evidence as provisional.

## 2. Per-series release gates

| Gate | sector_cap_price | sector_equal_price | sector_cap_total_return | sector_equal_total_return |
|---|---|---|---|---|
| Eligible ordinary equity universe and explicit group list | Required | Required | Required | Required |
| Effective-dated historical membership | Required for verified historical performance; current snapshot permits provisional only | Same | Same | Same |
| Raw price history and valid unit | Required | Required | Required | Required |
| Point-in-time issued shares | Required: directly observed as-of each applied price date | Not an input to equal weighting | Required | Not an input to equal weighting |
| Event/divisor continuity | Required for relevant price adjustments and non-market share changes | Required for relevant price adjustments | Required | Required |
| Verified cash-dividend history | Not required | Not required | Required and complete over the period | Required and complete over the period |
| Approved dividend reinvestment convention | Not required | Not required | Required | Required |
| Official benchmark parity | Not a direct prerequisite for calculation, but required for any official parity claim | Same | Same | Same |
| Production identity and staging/API safety | Required | Required | Required | Required |
| Deployed API/UI truthful state | Required | Required | Required | Required |

A group can be Price Return provisional/verified while its Total Return remains blocked. A current-snapshot calculation is provisional even when the arithmetic tests pass.

## 3. Phase acceptance gates

### Phase 0 — data and runtime audit

Accept only when:

- The live source DB path is tied to a running collector/exporter process and actual host mount.
- The API Sidecar path is tied to the deployed API process and actual host mount.
- Any index writer/backfill process is explicitly identified; its target physical identity is compared with the API reader target.
- Schema, primary keys, unique constraints, indexes, FKs, rows, invalids, nulls, duplicate keys, date ranges, universe, classification, price/share/event/dividend coverage and data gaps are reported.
- Read-only audit preserved database device/inode, file size and appropriate before/after evidence; no write, migration, WAL checkpoint or journal-mode change was attempted.
- Current eligible ordinary equity universe and every group/instrument state are reconciled with ins_code.
- Scoped snapshot is WAL-consistent, bounded, passes snapshot integrity_check, and has retained origin lineage.
- Exact 47-workbook tests are limited to the current manifest; no 249 corpus is run without explicit owner authorization.

**Current status:** repository tools are prepared; owner-run production measurements pending.

### Phase 1 — calculation engine

Accept only when:

- Formula/unit contracts are explicit and deterministic.
- Four distinct series identifiers use approved weighting/share/return methodology.
- Base value is 1000; base date and differing history starts are explicit.
- Capital weights use correct prior-session capitalization.
- Equal weighting follows monthly rebalancing unless owner approves another schedule.
- No future shares, sample shares or current fallbacks are used as observed historical data.
- Missing/invalid prices do not silently become zero returns.
- Price and Total Return readiness gates are independent.
- Formula and edge tests pass, including event continuity, future-share rejection and missing/stale behavior.

**Current status:** Phase 1–3 engine, adapter and checkpoint regressions passed in run 48426223712 (94 focused tests total). The latest exact-47 real-data integration rerun is run 48426224057 and was still executing its full three-phase Workbook step at the last check. The earlier complete exact-47 integration (48396535206) completed all four series in 11 of 20 groups; nine groups failed closed on missing observations in the selected legacy Workbook sample. This is controlled sample evidence only; production inputs, official daily-price history, historical membership, units and methodology remain unverified.

### Phase 2 — membership and corporate events

Accept only when:

- Every membership interval has source provenance and effective-date evidence.
- Overlapping/conflicting intervals are rejected or explicitly resolved.
- New listing, removal, group transfer and all supported event categories have deterministic treatment.
- Old/new share counts, ratio, cash amount, effective date and source document are retained when applicable.
- Unverified raw actions cannot enter the verified event stream.
- Divisor continuity tests pass per supported event type.

**Current status:** models/adapters exist; actual historical membership and complete event evidence remain blocked.

### Phase 3 — historical backfill

Accept only when:

- Input fingerprints include price, shares, membership, action/dividend evidence, algorithm version and readiness gates.
- Repeated runs are idempotent.
- Restart resumes from valid checkpoint only.
- Changed historical prefix is detected.
- Rebuild is atomic for all enabled series on each date.
- Expanding Price-only history to four series requires a full-origin rebuild; no mixed partial checkpoints.
- Failed sessions do not advance checkpoints.
- Weight sums, applied dates and event transitions pass.
- Real run is staged, checkpointed, restartable and independently reconciled; synthetic 5x memory is not physical scale evidence.

**Current status:** checkpoint/resume (19) and Workbook adapter (14) tests passed in run 48426223712. The exact-47 blocker diagnosis found no parser/date/duplicate/conflict defect in the nine selected target workbooks; all nine lack an accepted same-day `holdings_history.price` on the reported stop and have as-of shares available. The 47 workbooks contain no dedicated daily `prices` sheet. A production-source backfill remains blocked pending an official daily-price export, live source audit, historical membership, complete dividend evidence and physical SQLite-scale validation.

### Phase 4 — official benchmark validation (mandatory)

Accept only when:

- Exact official index code, name and category are preserved.
- Raw official history and retrieval timestamp are archived with SHA-256.
- Base date/value, weighting, share basis, return convention, membership, corporate action, rebalancing, currency and price units are available.
- The comparator rejects methodology mismatch.
- Differences use common observation dates and include daily/cumulative/index-level deviations, missing dates, tolerance and root cause.
- Owner has approved the methodology alignment evidence.

Synthetic benchmark tests are not official parity.

**Current status:** pending_methodology_alignment. Offline candidate and methodology-behavior regressions passed in run 48396278484, but no archived official history, owner-approved methodology alignment, or numerical official parity proof is available.

### Phase 5 — storage/API

Accept only when:

- Index definitions use group-qualified stable IDs.
- Daily values and weights commit transactionally and idempotently.
- API reads from the intended production Sidecar.
- HTTP GET opens SQLite mode=ro and query_only=ON; it performs no schema initialization/migration or journal change.
- Missing Sector Index tables return unavailable/503, not schema creation.
- Blocked/unavailable Total Return values are not included in history, rankings, comparison or latest-value cards.
- Old unqualified active rows are never promoted to verified.
- API reader/writer physical DB identity is verified on the deployed host.

**Current status:** route-level read-only behavior and isolated staging CLIs passed the Phase 0–5 regression in run 48395825282. Production reader/writer physical identity remains blocked pending host/container evidence.

### Phase 6 — dashboard

Accept only when:

- Persian شاخص‌ها navigation and existing site behavior remain intact.
- Every series/group shows status and date range.
- Unavailable values are not rendered as zero or placeholder data.
- Provisional current-snapshot values are explicitly labelled and not presented as official historical performance.
- Blocked Total Return and incompatible benchmark comparisons remain unavailable.
- Loading/error/empty states and mobile/browser smoke tests pass against intended deployment API.

**Current status:** UI data-contract tests, embedded JSX parsing and Phase 0–5 regressions passed in run 48396147905. Deployed browser verification against the production API remains outstanding.

### Phase 7 — advanced analytics

Accept only when:

- Momentum/volatility/drawdown use defined exchange-observation windows and annualization.
- Breadth excludes missing/invalid returns from unchanged counts.
- Concentration uses the correct applied previous-period weights.
- Relative Strength uses compatible verified benchmark and sector series.
- Sector Rotation is unavailable if the official benchmark is unavailable or methodologically incompatible.
- Historical window completeness and data-quality status accompany rankings.
- Synthetic tests and live staged-data reconciliation pass.

**Current status:** Phase 7 analytics tests and Phase 0–6 regressions passed in run 48396501779. Official benchmark alignment and verified historical input coverage remain blockers.

## 3A. Latest repository CI evidence (2026-12-10)

These are distinct GitHub Actions runs on the named branch commits; a passing CI run validates the tested code paths, not live production data.

| Scope | Run | Tested commit | Result |
|---|---|---|---|
| Provider snapshot/export + full project tests | [48394856535](https://github.com/ITMAhDIK/tsetmc_holders/actions/runs/48394856535) | `f7027d328917e0f24d083cc6731168ef0bc7b229` | Success |
| Site Phase 0–5 and operator/staging CLI regression | [48395825282](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48395825282) | `37e6e0cf38a4ad9fe5f768a49195134e2e5bf7a0` | Success |
| Dedicated Phase 0 exact-47 workbook audit | [48408252376](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48408252376) | `f270abdf0c4c108fe2180899efeb72589912d817` | Success; 47/47 files, 651,422,876 bytes, zero required-sheet/schema failures. Structural evidence only. |
| Phase 1–3 exact-47 real-workbook integration (prior complete run) | [48396535206](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48396535206) | `4bdad85724594ef65f3ee6b27e63e7174da32a75` | Success; 20 groups exercised, 11 all-series complete, 9 data-blocked. Controlled sample only. |
| Phase 4 behavioral/offline benchmark validation | [48396278484](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48396278484) | `2fe690cb54de2e7e491f633389389e85deccbec8` | Success; not official numerical parity |
| Phase 6 UI contract/JSX and Phase 0–5 regression | [48396147905](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48396147905) | `d82fb6e87e14541e02d6e7286b9c6d9b8f186bff` | Success; not deployed browser verification |
| Phase 7 analytics + Phase 0–6 regression | [48396501779](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48396501779) | `c8b2f8551ffab1b7c71c1bf2b725ea857b5f0caa` | Success |

The exact-47 manifests were compared directly: both contain 47 unique filenames and identical expected byte sizes, sourced from dataset commit `679ecac29ecf182da00c64c2400ef84664947ab2`. The 249-workbook and scale workflows remain manual-dispatch-only; none was run as part of this work.

## 3B. Nine-instrument price blocker investigation (2026-12-10)

The exact-47 diagnostic uses the previously validated JSON/TSV manifests and checks each of the nine target workbook blob SHA/size. Its synthetic tests cover date cross-checks, same-day deduplication/conflicts, invalid prices and dedicated `prices` sheet handling.

Findings from the generated JSON/CSV diagnostic output:

- All nine have no accepted same-day `holdings_history.price` observation on the reported stopping date.
- All nine have a valid point-in-time issued-share count as of the stopping date; share reconciliation is not the blocker for these dates.
- All nine have zero conflicting same-day price dates, zero `price_date`/`date_gregorian` mismatch rows, zero Jalali/Gregorian mismatch rows and zero invalid/non-positive nonempty price rows.
- Repeated same-day prices across holder rows are identical and deduplicated; the duplicate row counts are reported in the diagnostic CSV.
- The selected 47 workbooks have no dedicated `prices` worksheet, so this sample does not prove whether the official Provider `trading_days` store contains the missing daily prices.
- Bekab (group 31, `70219663893822560`) is special: its last accepted price before the reported stop is 2009-04-21, but accepted prices resume on 2009-05-17 and continue to 2026-11-07. The 2009-04-28 stop is therefore not its last Workbook price date; it is the first failed required group observation after the three-session carry limit. The selected sample does not include an authoritative exchange calendar to label intervening dates.

Root-cause classification for all nine is `no_same_day_source_price_observation_at_stop` in the selected legacy Workbook input, with `is_code_defect=false`. This does **not** prove that the exchange did not trade or that the Provider's persisted daily-price archive lacks the observation. No explicit `data_gaps` price interval covers any of the nine reported stop dates. The root cause is therefore a missing accepted observation in the authorized workbook sample, with authoritative daily-source availability still unverified.

The Provider already exports official raw daily close from persisted `trading_days` into a `prices` worksheet (`p_closing`, exact endpoint, raw-unadjusted basis, `is_trading_day`, `data_status`). Site now accepts that sheet under strict source/date/trading validation when present. This fixes a forward-compatibility gap for new Provider exports; it does not backfill the old 47 Workbook files.

Diagnostic run [48428848757](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48428848757) was rerunning the Markdown report after a report-rendering-only key mismatch was fixed. An earlier run (48427071215) successfully generated JSON/CSV but failed while rendering Markdown; no calculation gate or data-quality rule failed in that run.

## 4. Group and date-range readiness matrix

For each group and each series, record:

- Group code/name and ins_code member list.
- Eligible constituent count; included/excluded/unresolved states and reasons.
- Membership status: verified, partially_verified, current_snapshot_only, unavailable.
- Price date coverage, instruments with data, invalid/conflicting price count, start/end dates.
- Point-in-time observed shares coverage by price date, observation basis and age distribution (min/p50/p90/max).
- Corporate-action rows grouped by source and verification; verified-action coverage.
- Dividend notices separately from verified cash-dividend events; Ex-date/DPS coverage and explicit completeness evidence.
- Missing/stale counts and reasons, without inferring calendar states from absence.
- Methodology ID, source snapshot ID/schema hash, manifest/checksum references.
- Status and exact reasons for every series.

The JSON schema is stored at docs/sector_indices/schemas/sector_index_readiness.schema.json. The read-only staging readiness tool emits per-group Price/Total Return status; it is evidence about the isolated staging import, not production.

## 5. Global publication stop conditions

Do not publish any series when:

- The live source DB or Sidecar path is ambiguous.
- Reader/writer targets cannot be proven to be the intended physical file.
- Export bundle checksum/origin/row-count validation fails.
- The staged database is not physically distinct from the operational Sidecar.
- The price field or unit is ambiguous.
- Required point-in-time shares are absent for cap series.
- The membership basis is presented as historical when only a current snapshot exists.
- Required event/dividend evidence is unverified or incomplete.
- The benchmark methodology is incompatible but the UI presents an official comparison.
- API read path has write/migration side effects.
- A test/CI pass is being substituted for any production evidence gate.

## 6. Current readiness summary (repository evidence only)

| Area | Current state |
|---|---|
| Source contract/export and scoped snapshot tools | Implemented; production source audit/export not run |
| Current exact 47 workbook scope | Dedicated Phase 0 audit 48408252376 succeeded (47/47, 651,422,876 bytes; structural only). Prior Phase 1–3 run 48396535206 exercised 20 groups: 11 all-series complete, 9 missing-price blocked. Updated Phase 1–3 rerun 48426224057 was in progress at last check. |
| Price Return calculation | Provisional path is supported; actual instrument/group coverage not yet established |
| Cap-weighted Price Return | Blocked for groups/date ranges without complete directly observed as-of shares |
| Equal-weight Price Return | Provisional where group price history exists; historical membership and units remain unverified |
| Cap-weighted Total Return | Blocked: no complete verified dividend stream and no approved reinvestment convention |
| Equal-weight Total Return | Blocked for the same dividend/methodology reasons |
| Phase 4 official benchmark | pending_methodology_alignment |
| Production API reader/writer identity | Blocked pending host/container reports |
| Deployed dashboard | Not verified |
