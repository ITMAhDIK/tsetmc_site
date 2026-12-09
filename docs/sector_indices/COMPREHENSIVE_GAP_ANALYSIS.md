# Comprehensive Sector Index Gap Analysis

**Audit date:** 2026-12-10  
**Primary branch:** ITMAhDIK/tsetmc_site — own_index  
**Provider branch:** ITMAhDIK/tsetmc_holders — feature/sector-index-export-integration

## 1. Scope, branch boundaries, and evidence

The audit covers the Sector Index calculation engine, source export/import contract, source audit and scoped snapshot tools, historical backfill, storage, API, dashboard and analytics. Changes for this task stay on Site own_index. The provider branch remains separate. No changes are made to either repository's main branch. No merge, rebase, reset, force-push, deployment or production database operation is part of this task.

At the beginning of the current remediation pass, GitHub comparison reported:

| Repository | Working branch | Main SHA | Ahead | Behind | Interpretation |
|---|---|---|---:|---:|---|
| tsetmc_site | own_index | d2505d1214ad86edde0fec27e43665f4f849bfd0 | 567 | 137 | Diverged; do not synchronize with main |
| tsetmc_holders | feature/sector-index-export-integration | 6edc8b60fc8701b40a322454e0dd27a07bf490c0 | 46 | 0 | Provider feature branch based on main |

The Site comparison's merge base was 714ec3668e0fc2154af25c58705176c9d4df79e7. Ahead/behind values are a checkpoint before later remediation commits, not a permanent count.

This session has GitHub repository access but no SSH, host/container shell, local clone, production SQLite access or deployed application session. No production database was opened, queried, snapshotted, integrity-checked, migrated or modified. Compose files are repository configuration evidence only; they do not prove which Compose file or paths are deployed.

### Evidence vocabulary

| Evidence | What it proves | What it does not prove |
|---|---|---|
| Repository implementation | A code path exists on a branch | It has run successfully on real data |
| Unit/synthetic SQLite tests | Controlled fixtures satisfy assertions | Production data completeness |
| Exact selected-workbook tests | The pinned 47 workbooks satisfy the fixture contract | Full production-universe coverage |
| Full-corpus test | The corpus in that run passed | Production readiness or benchmark parity |
| Production audit | The identified live DB was measured read-only | Economic correctness without source/methodology validation |
| Official benchmark comparison | Agreement under aligned definitions and archived official inputs | Correctness outside the compared method/date range |
| Deployed API/browser test | The deployed app served the observed payload/UI | Readiness for series not measured |

## 2. Repository and architecture map

### Provider repository: tsetmc_holders

| Component | Responsibility |
|---|---|
| equity_universe | Stored instrument universe and eligibility decision |
| instrument_classifications | Current TSETMC sector/subsector classification snapshot |
| trading_days | Stored daily price observations |
| company_share_counts | Raw dated/issued-share observations and their basis |
| corporate_actions | Raw action observations from available source endpoints |
| price_adjustment_observations | Separate adjusted/unadjusted price evidence |
| dividend_notices | CODAL notice-discovery evidence; not verified cash-dividend events |
| collection_coverage, data_gaps | Request status and known data gaps |
| sector_index_export.py | Deterministic contract v1.0 export with manifest and checksums |
| tools/sector_index_live_source_audit.py | Read-only SQLite schema/data audit |
| tools/create_sector_index_snapshot.py | Bounded WAL-consistent scoped snapshot into a new file |

The exporter preserves the distinction between current classification, raw action, price adjustment, dividend notice, directly observed issued-share count and derived/sample share value. Its price basis is raw, unadjusted official close. The manifest says price unit/currency verification is unverified. It cannot restore precision already lost upstream when non-integral Decimal values were converted to float before SQLite persistence.

### Site repository: tsetmc_site

| Component | Responsibility |
|---|---|
| sector_index_service/engine | Index return, market-cap weighting, equal weighting, action/divisor calculations |
| sector_index_service/models | Immutable index, point, constituent and action models |
| sector_index_service/adapters/sqlite_adapter.py | Read staged/source-shaped data and build engine inputs |
| sector_index_service/adapters/phase2_event_adapter.py | Load effective-dated membership and event evidence |
| sector_index_service/adapters/export_contract_adapter.py | Validate source bundle and import it into a new staging SQLite file |
| sector_index_service/repositories | Index definitions, daily values, weights, constituents and checkpoints |
| sector_index_service/jobs | Daily calculation and checkpointed historical backfill |
| sector_index_service/validation | Official reference import and methodology gates |
| sector_index_service/read_api.py | Read-model queries for detail, history, compare and ranking |
| sector_index_service/analytics.py | Breadth, volatility, drawdown, concentration, relative strength and rotation |
| site_api/dispatch.py | HTTP route integration |
| docs/sector-indices-data.js, docs/index.html | Frontend transforms and Persian Sector Index page |

Index writer schema creation belongs to writer initialization. HTTP GET must not create or migrate it. The Sector Index GET route has now been changed to use a dedicated SQLite mode=ro connection with query_only enabled; an absent read model returns 503 rather than creating schema.

## 3. Phase-by-phase implementation audit

| Feature / phase | Implemented? | Tests passed? | Production evidence? | Remaining gap |
|---|---|---|---|---|
| Phase 0 — audit contracts | Yes: Site read-only audit, Provider source audit and runtime identity/readiness tools exist. | Synthetic audit and operator/staging CLI regressions passed in Site run 48426162287; exact-47 structural audit passed in 48408252376. | No | Operator must still run read-only reports against proven active production paths. |
| Phase 0 — workbook scope | Dedicated exact-47 audit run 48408252376 succeeded: 47 files, 651,422,876 bytes, all required eight-sheet schemas valid. | Exact-47 Phase 0 workbook audit passed; structural evidence only. | No | None of the selected workbooks has a dedicated prices sheet; this does not certify daily-price coverage or production SQLite. |
| Phase 1 — four-series engine | Yes: cap/equal × price/total-return foundations, base 1000 and weighting models. | 24 engine tests passed in updated Phase 3 run 48426223712; exact-47 integration rerun 48426224057 is in progress. | No | Inputs, units, membership and events remain provisional. |
| Phase 2 — membership/events | Yes: effective-dated membership repository, event adapter and supported event types. | 15 membership/event tests passed in updated Phase 3 run 48426223712. | No | No authoritative historical classification feed or complete real-world event set is proven. |
| Phase 3 — backfill | Yes: checkpoints, fingerprints, resume, rebuild and failure ledger. | 19 checkpoint/resume tests passed in updated run 48426223712. | No | Validate actual source coverage and physical SQLite scale. |
| Phase 4 — official benchmark | Yes: methodology-gated importer and behavioral comparator. | Phase 4 behavioral/offline validation passed in run 48426162716. | No | No archived exact official code/history/methodology parity evidence. Gate remains pending. |
| Phase 5 — storage/API | Yes: group-qualified IDs, daily rows, weights and read services; HTTP route now opens read-only DB. | Read-only API and isolated staging CLI regressions passed in run 48426162287. | No | Production Sidecar identity, reader/writer alignment and deployed route verification. |
| Phase 6 — dashboard | Yes: Persian tab, group summaries, charts and transforms. | UI/JSX contract checks passed in run 48396147905; Phase 7 run 48427154808 also passed its Phase 0–6 regression. | No | Deployed browser/API smoke, real-data state and visual QA. |
| Phase 7 — analytics | Yes: breadth, volatility, drawdown, concentration, benchmark-relative strength/rotation. | Phase 7 tests and Phase 0–6 regression passed in run 48427154808. | No | Official compatible benchmark and real group histories. |
| Source export | Yes: contract v1.0, deterministic full/delta bundle, manifest, SHA-256 and origin lineage. | Provider focused/full suite previously passed on older tested code. | No | Export only from a verified scoped snapshot of the actual source DB. |
| Scoped snapshot | Yes: bounded read-only WAL snapshot into new path; no-replace publication. | Provider snapshot/export tests previously passed. | No | Source WAL/SHM readability, capacity, concurrent load and WAL growth need operator check. |
| Site staging import | Yes: full-bundle adapter imports a new isolated DB and checks integrity; guarded CLI added. | Synthetic staging and read-only CLI regressions passed in run 48426162287. | No | Run only after active Sidecar is identified independently. |
| Runtime DB identity | Dedicated operator tool added: explicit paths, device/inode, mountinfo, WAL/SHM and process args. | Runtime identity and readiness tests passed in the current Phase 0–5 regression run 48426162287. | No | Host/container reports must be compared; active writer process is not established. |
| Per-group readiness | JSON schema and read-only staged-input readiness report added. | Synthetic staged-input readiness tests passed in run 48426162287. | No | Run on an actual isolated staging export; no production readiness report exists. |

### Earlier CI evidence (historical; not current remediation verification)

- Phase 4 run 47524529294: 59 controlled tests passed (20 Phase 1, 13 Phase 2, 12 Phase 3, 14 Phase 4).
- Phase 0–5 run 47525170401: 167 controlled tests passed.
- Phase 6 run 47526614377: 110 controlled assertions passed across Node/JSX and Phase 0–5 regression tests.
- Phase 7 run 47529083590: 123 controlled tests passed, including 13 Phase 7, 92 Phase 0–5 and 18 Node tests.
- Provider export/snapshot run 48383274388: 10 focused tests and 500 full Provider project tests passed on the then-tested code.
- Site export-contract run 48383299203: 6 adapter and 24 engine tests passed on the then-tested adapter code.

These results predate this remediation pass. They are evidence for the commits named in their phase records, not proof that the latest changes are green. New and modified tests must pass current CI before the remediation is labelled CI-verified.

## 4. Repository-side defects found and remediated

1. **Workbook scope drift:** the Phase 1–3 manifest contained 48 entries, while the explicit current scope is 47. The extra file وسپهر3_7938050719939504.xlsx was removed from the current manifest; the Phase 0 TSV now mirrors the same 47 files. Count assertions and report names were updated. Old 48-file evidence is historical only.
2. **Automatic 249-file execution:** full-corpus workflows were Push-triggered. The full-dataset/scale workflow and 249-workbook audit are now manual-dispatch only. This task does not dispatch them.
3. **Price Return coupled to Total Return:** previous adapters/backfill refused all series without verified dividend data. They now permit Price Return independently; Total Return requires explicit completeness certification and authoritative Ex/effective date, positive amount and verified-row evidence. A zero-row dividend interval is acceptable only when the caller explicitly certifies its completeness.
4. **Generic event date promoted to Ex-date:** raw date/event_date is no longer promoted to a dividend Ex-date; it remains excluded and the TR gate fails closed.
5. **Checkpoint mixing risk:** backfill now tracks enabled series, fingerprints readiness gates and requires a full-origin rebuild when prior Price-only checkpoints are extended to four series.
6. **Unverified currency assertion:** model/backfill defaults no longer silently claim IRR; they use UNVERIFIED until currency and unit semantics are evidenced.
7. **False active API state:** new writes persist explicit readiness status, legacy active rows are exposed as provisional, and blocked Total Return histories are hidden from detail/history/rankings.
8. **Benchmark contamination risk:** Relative Strength requires a verified sector series and compatible certified official benchmark; provisional histories stay unavailable for market-relative claims.
9. **Write-capable HTTP GET:** Sector Index GET no longer calls the general api.sidecar() helper. It opens the existing file read-only and fails closed if the read model is not initialized.
10. **Missing operator tooling:** read-only runtime identity and per-group staged-input readiness tools, a guarded staging CLI, and a JSON readiness schema have been added.

## 5. Actual data blockers

### Instrument universe and groups

The previous 724-instrument/47-group reference and approximately 1,184 eligible-equity measurement are not accepted as current counts. The authoritative inventory must be freshly measured from the identified operational equity_universe table under the current eligibility rule: decision='eligible', kind='ordinary_equity', market in ('TSE','IFB','IFB_BASE').

The export/audit use ins_code as identity. Ticker names are descriptive only. Every instrument must be included, excluded with a specific reason, or unresolved. Unclassified and conflicting IDs must remain visible.

### Price history

- The Provider export selects raw, unadjusted official close (p_closing) from persisted trading_days and writes it to a dedicated prices worksheet with endpoint, source URL, retrieval timestamp and trading-day/data-status metadata.
- The source contract says currency and price units are unverified. Numerical returns do not establish price unit/currency or production methodology approval.
- Missing rows are not automatically holidays, no-trade dates, suspensions, pre-listing periods, delistings or ingestion failures.
- Adjusted-close observations remain separate; the engine must not use adjusted prices and also apply the same event through the divisor.

### Exact-47 sample price coverage and adapter compatibility (2026-12-10)

The dedicated Phase 0 exact-47 artifact for run [48408252376](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48408252376) was inspected directly. It records exactly the legacy eight workbook sheets for all 47 files; **none of the 47 selected workbooks contains a separate `prices` worksheet**. All nine blocked instruments do have `holdings_history` and `company_history` rows extending into Jalali 1405/08, but this is holder-snapshot coverage, not proof of an official daily close on every session.

The Phase 1–3 artifact [48396535206](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48396535206) identifies the same nine first blocking observations as the integration report: groups 27, 29, 31, 34, 44, 54, 56, 66 and 70. The report's `success` conclusion means the fail-closed integration assertions passed; it does not mean those nine histories were complete.

The Site adapter now supports the Provider's dedicated `prices` worksheet as the preferred price source when present. It only accepts an identity-matched, date-consistent, raw-unadjusted `p_closing` from the expected TSETMC endpoint when the row is explicitly marked `observed` and `is_trading_day=true`. No-trade reference values, adjusted-price rows and same-day conflicts remain excluded. Legacy workbooks without this sheet still use the old holder-row path with an explicit warning. This compatibility fix does not add missing price rows to the selected 47 files.

The next legitimate coverage input is a new workbook/export containing the same canonical instruments' persisted Provider `trading_days` observations. Whether each missing date is present in that Provider database remains unverified until a fresh export or source audit is run; this GitHub-only task does not run a collector or access production SQLite.

### Issued shares

- Only observed_asof sourced from directly dated instrument history is eligible as the engine denominator.
- bracketed_equal_samples, current snapshots and inferred values are not direct historical observations.
- The staging report records per-price-date observed/missing status and share-age distributions without inventing a maximum-age threshold.
- Cap-weighted Price Return is blocked where required point-in-time shares are absent. Equal-weight Price Return has a distinct price/membership gate.

### Membership and corporate actions

- Current cSecVal/lSecVal is a current snapshot, not historical membership.
- No source evidence currently proves complete effective-dated sector transfers, new listings or removals across the entire requested history.
- Raw corporate actions and price adjustment observations are not automatically verified economic events. Share-count change alone does not identify a bonus issue, rights issue, split or dividend.
- IPO inclusion, delisting, rights, group transfer, divisor handling and stale/suspension policy require authoritative event evidence and approved policy.

### Cash dividends and Total Return

The Provider exporter sends dividend_notices as notices; it does not transform them into verified cash_dividends. A parsed DPS without verified Ex-date, currency, gross/net convention and source evidence is insufficient. Do not infer Ex-date from assembly date, payment date, market-price movement or adjustment ratio. Total Return remains blocked per group/period until a complete verified event history and approved reinvestment convention exist.

## 6. Methodology and benchmark blockers

The current equal-weight default is monthly. The total-share capitalization basis is represented separately from free float; no float history is fabricated. Open/owner-approval decisions include: total shares vs free float; gross/net dividend reinvestment; event/divisor rules; IPO/delisting; group-transfer effective-date semantics; stale/suspension thresholds; different series start dates; price/currency units; official benchmark alignment.

Phase 4 is mandatory. Behavioral continuity tests do not demonstrate numerical parity. A benchmark cannot be called official solely because its label resembles an official TSETMC index or because a Fundai record is TSETMC-sourced. Preserve exact official code/name, archived raw history, SHA-256, dates/base, weighting/share basis, return convention and methodology. Do not spend paid API credits without owner approval.

## 7. Scale and workbook policy

The current manifest and Phase 0 TSV each contain exactly 47 XLSX files, derived from the 47 smallest XLSX blobs in dataset commit 679ecac29ecf182da00c64c2400ef84664947ab2. Their filenames and expected sizes are identical; the formerly appended 48th file is excluded. The dedicated Phase 0 structural audit and earlier Phase 1–3 integration both succeeded, but the calculation result remains partial. A new Phase 1–3 rerun against the updated price-sheet-compatible adapter is [run 48426224057](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48426224057) and was still in progress at the time of this update.

The 249-file workflow is manual-dispatch only. The previously described 5x in-memory engine load is not a physical SQLite ingestion benchmark. No physical 5x scale claim is made. An isolated SQLite harness may later be generated from schema/patterns in the exact 47-file sample and labelled synthetic; report DB size, inserts, calculation time, peak memory, checkpoint size, resume time and query performance.

## 8. Prioritized remediation and acceptance

| Priority | Remediation | Repository status | Required verification |
|---:|---|---|---|
| P0 | Correct 47-file scope and stop automatic 249-file runs | Implemented on own_index | Current exact-47 workflow success; do not dispatch full corpus |
| P0 | Keep Site HTTP index reads read-only | Implemented; tests added | Phase 5/API tests, schema/journal invariance and write rejection |
| P0 | Separate Price Return and Total Return | Implemented in adapter/jobs | Engine, adapter, backfill and API tests; no uncertified TR rows |
| P0 | Read-only host/container DB identity | Tool added | Owner runs on host/containers and compares device/inode/mount reports |
| P0 | Fresh source audit and scoped snapshot | Provider tools already exist | Operator audit, active path proof, WAL/space preflight, snapshot report |
| P1 | Per-group staged-input readiness | Tool/schema added | Run on staged full export; reconcile every group and instrument |
| P1 | Historical effective-dated membership | Not solved by current snapshot | Find authoritative archive/endpoint or limit verified series start dates |
| P1 | Verified event/dividend stream | Not solved by current export | CODAL/TSETMC source document, effective date, amount, verification and completeness |
| P1 | Phase 4 official benchmark | Behavioral importer exists; data gate blocked | Archived official history and signed methodology register |
| P2 | Physical SQLite scale and deployed browser QA | Not completed | Synthetic 47-derived scale test and owner-operated deployed smoke test |

A phase is accepted only when code, tests, source evidence and deployment checks meet PRODUCTION_READINESS_GATES.md. Green CI does not override a failed production-data gate.
