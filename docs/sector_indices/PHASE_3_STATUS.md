# Phase 3 — Historical Sector Index Backfill

**Branch:** `own_index`  
**Status:** Incremental calculation and checkpoint/resume engine implemented; designated-dataset audit completed. Full historical backfill is intentionally blocked until the source-history gaps below are resolved.

## Implemented

- `sector_index_service/engine/incremental_calculator.py` calculates a single trading session from a persisted prior state. The state contains the previous session's closes and issued shares, active constituents, index level, constituent weights, and equal-weight rebalance key.
- `sector_index_service/repositories/backfill_checkpoint_repository.py` stores per-group/per-series/per-date checkpoints and an idempotent error ledger.
- `sector_index_service/jobs/checkpointed_backfill.py` runs the four series one trading date at a time.
- `sector_index_service/adapters/workbook_dataset_adapter.py` reads the designated XLSX dataset in read-only mode, deduplicates repeated same-day prices, requires `price_date == date_gregorian` for fresh closes, reconciles issued shares as-of each price date, and rejects conflicting values. It only materializes a previous close when the workbook's `data_gaps` sheet explicitly identifies a `no_price_record_for_date` gap and states that `prev_close_price` is separately available for the `closing_price_daily_list` endpoint. Such rows are marked `stale`, `carried_forward`, and `source_gap_verified`, and are capped at three group sessions. Shareholder-snapshot gaps never authorize price carry. Explicit Phase 2 suspension events override this evidence and remain fail-closed. It labels the available group map as a current snapshot, not historical membership.
- Each date's four index points, four constituent-weight snapshots, and four checkpoint states are persisted in one `BEGIN IMMEDIATE` transaction. A failure rolls back the complete date bundle.
- A cumulative input fingerprint is stored at every checkpoint. It includes stale/carry-forward/source-gap provenance as well as price, shares, eligibility, membership, and actions. Appending later dates preserves the existing prefix fingerprint and resumes after the last completed date.
- A changed historical prefix is rejected by default. A caller must supply `rebuild_from_date`; the runner verifies that the prefix before that date is unchanged before deleting/rebuilding the affected suffix.
- Existing index points without checkpoints cannot be silently treated as resumable; an explicit rebuild is required.
- The runner refuses to create the four-series bundle unless the caller explicitly certifies both effective-dated historical membership and complete verified dividend history. Both readiness flags default to false.

## CI verification

Historical Phase 3 baseline workflow: [run 47550644794](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47550644794) — success. The updated price-sheet-compatible adapter and the current Phase 3 suites were rerun in [run 48426223712](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48426223712) — success.

- Updated Phase 1 engine regression: 24 tests passed.
- Updated Phase 0→Phase 2 integration regression: 22 tests passed.
- Updated Phase 2 membership/events: 15 tests passed.
- Updated Phase 3 checkpoint/resume: 19 tests passed.
- Updated Phase 3 workbook adapter: 14 tests passed, including dedicated official `prices` sheet acceptance, rejection of no-trade/adjusted observations, and conflicting daily closes.

Total in the updated Phase 3 workflow 48426223712: **94 tests passed**.
- Compile step passed.
- The checkpoint algorithm version is now `sector-index-phase3-v3`; prior v2 checkpoints require an explicit rebuild.

The Phase 3 tests cover idempotent reruns, append-only continuation, changed historical input rejection, controlled suffix rebuild, preservation of an unchanged prefix, algorithm-version gating, missing-member error logging, all-series transaction rollback, legacy points without checkpoints, and source-readiness gates.

## Audit of the designated dataset

The audit was run against the exact repository `ITMAhDIK/tsetmc-affinity-test-data`, checked out by the dedicated GitHub Actions workflow.

Structural dataset audit: [run 47426159343](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47426159343) — success. A deeper streaming validation using the workbook adapter is running in [run 47427122283](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47427122283); its result will supersede metadata-only estimates when complete.

| Audit item | Result |
|---|---:|
| Instrument workbooks | 249 |
| Instrument classification workbook | 1 |
| Sector reference instruments | 724 |
| Dataset instruments mapped to a sector reference | 179 |
| Dataset instruments not mapped | 70 |
| Sector groups represented in the mapped subset | 36 |
| Workbooks with required price columns | 249 |
| Workbooks with required issued-share columns | 249 |
| Corporate-action rows | 1,609 |
| Cash-dividend amount field in corporate-action schema | Not present |

The workbook metadata reports 473,734 price records and 520,099 issued-share dates across the instrument files. These are aggregate metadata counts, not a claim that every instrument has complete common daily coverage. The audit also found 70 instruments without a match in the current 724-instrument sector reference.

## Blocking source gaps — do not bypass

1. **Historical sector membership:** the designated workbooks and the current sector reference do not provide effective-dated `cSecVal` membership intervals. The current sector reference cannot be silently applied to every prior date. Doing so would introduce survivorship/group-classification bias.
2. **Cash dividends:** the corporate-action workbook schema has no cash-dividend-per-share amount field, and a complete verified cash-dividend history has not been established. Total-return series must remain blocked.
3. **Corporate-action verification:** the 1,609 action rows include source-feed, dated-share-count-corroborated, and derived-from-issued-share-change statuses. These are not automatically equivalent to verified economic event terms. In particular, a change in issued shares does not by itself identify whether an event is a bonus issue, rights issue, split, or another capital event.
4. **Universe reconciliation:** 70 of the 249 instrument workbooks do not match the current sector reference. They remain unresolved, not silently excluded.
5. **Daily value reconciliation:** the current dataset audit validates workbook contracts and metadata coverage. Before calculation, the workbook adapter must deduplicate repeated same-day prices across holder rows, verify that prices agree within each instrument/date, reconcile them with dated issued shares, and emit per-instrument/per-date exceptions.


## Exact-47 nine-instrument price blocker investigation (2026-12-10)

### Method and evidence boundary

The investigation used only the exact owner-authorized 47 Workbook files from dataset commit `679ecac29ecf182da00c64c2400ef84664947ab2`. The JSON manifest and Phase 0 TSV were verified to contain the same 47 unique filenames and expected sizes. The previously appended 48th Workbook is excluded.

The dedicated Phase 0 artifact (run [48408252376](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48408252376), artifact `sector-index-phase0-workbook-audit`) was inspected. It confirms all 47 workbooks satisfy the legacy eight-sheet structural contract. None of the 47 includes a separate `prices` sheet. Thus the selected sample provides repeated holder-snapshot `holdings_history.price` values, not a complete daily-price archive.

For each blocked instrument, the diagnostic recomputed accepted daily prices using the same adapter rules: positive numeric `price`, parseable `date_gregorian` and `price_date`, exact equality between those two dates, and same-day agreement across repeated holder rows. It independently checked Jalali/Gregorian consistency, same-day conflicts, and dated issued-share availability. The authoritative exchange trading calendar is not part of the selected sample; no missing date is labelled a holiday, suspension or no-trade session.

### Instrument-by-instrument findings

| Group | Symbol / ins_code | Reported stop | Earliest accepted price | Latest accepted price | Accepted distinct dates | Positive raw rows | Identical duplicate rows removed | As-of shares at stop | Accepted price after stop? |
|---:|---|---|---|---|---:|---:|---:|---:|---|
| 27 | فجر۲ / `33973158128384967` | 2026-11-10 | 2008-12-06 | 2026-11-04 | 3,457 | 49,340 | 45,883 | 20,000,000,000 | No |
| 29 | وتوشه۳ / `32558370076411121` | 2026-11-10 | 2008-12-06 | 2026-11-04 | 3,454 | 48,883 | 45,429 | 13,000,000,000 | No |
| 31 | بکاب / `70219663893822560` | 2009-04-28 | 2008-12-06 | 2026-11-07 | 3,442 | 47,406 | 43,964 | 15,400,000 | Yes — 2009-05-17 |
| 34 | ختور / `50185721305191887` | 2026-11-10 | 2008-12-06 | 2026-11-04 | 3,455 | 44,645 | 41,190 | 7,350,000,000 | No |
| 44 | جم۲ / `10589770805157298` | 2026-11-10 | 2015-08-09 | 2026-11-04 | 2,219 | 43,188 | 40,969 | 18,000,000,000 | No |
| 54 | کپشیر / `57639364758870873` | 2026-11-11 | 2008-12-06 | 2026-11-07 | 3,458 | 47,546 | 44,088 | 6,000,000,000 | No |
| 56 | وسپه۳ / `15395217608228230` | 2026-11-09 | 2008-12-06 | 2026-11-03 | 3,452 | 48,166 | 44,714 | 51,700,000,000 | No |
| 66 | ملت / `13611044044646901` | 2026-11-10 | 2012-05-30 | 2026-11-04 | 2,799 | 44,224 | 41,425 | 30,657,213,899 | No |
| 70 | ثامان۳ / `33691604510941113` | 2026-11-10 | 2008-12-06 | 2026-11-04 | 3,457 | 46,441 | 42,984 | 700,000,000 | No |

Across all nine exact target dates:
- No accepted same-day price observation exists in the selected Workbook input.
- Zero same-day conflicting-price dates were found.
- Zero positive price rows had `price_date != date_gregorian`.
- Zero Jalali/Gregorian date mismatches were found.
- Zero invalid/non-positive nonempty price rows were found.
- All nine had an unambiguous as-of issued-share observation on the reported stop date; the price blocker is not an issued-share blocker.
- Repeated identical values across holder rows were correctly deduplicated. Those duplicate row counts are expected in shareholder-level exports and are not evidence of conflicting prices.
- The Workbook `data_gaps` entries did not provide an explicit price-gap interval covering any of the nine exact stop dates. They therefore do not prove that the exchange had no trade on those dates.

### Price source and share-observation detail

The positive `holdings_history.price` rows for all nine targets are identified as field `pClosing`, but their recorded `source_endpoint` values are holder-history routes such as `Shareholder/{insCode}/{dEven}` and `Shareholder/GetShareHolderHistory (share_id=...)`. They are not rows exported from the Provider's dedicated `ClosingPrice/GetClosingPriceDailyList` daily-price collector. This is why a workbook can have many thousands of valid `pClosing` observations while still having no close recorded on the exact required group session.

The diagnostic found no ambiguous or conflicting `company_history` share-count dates for these targets and could align a share count as-of every accepted price date. It also found an as-of share count available at each reported stop. That does not mean all nine have a direct share observation on the stop date: Bekab has a direct 2009-04-28 share record; the other eight use the latest valid share observation on or before their stop. The issue remains the price row, not the absence of an as-of share value at that point.

The workbook `data_gaps` sheets contain many explicit `no_price_record_for_date` entries, but none of the diagnostic's intervals covers the exact reported stop date. Therefore the evidence supports 'no accepted price row in the selected holder-history Workbook at the stop date'; it does not support 'the exchange definitely had no trade on that date'.
### Root cause classification

**All nine stops are source-observation coverage limitations in the selected 47 Workbook sample, not demonstrated date-parser, numeric-parser, same-day deduplication, conflict-handling, or share-reconciliation defects.** The first failing stage for all nine is `source_price_observation`: there is no accepted same-day close in the legacy `holdings_history` rows at the reported stop date. The diagnostic marked `is_code_defect=false` for all nine.

Bekab is materially different from the other eight. Its Workbook contains accepted prices after 2009-04-28, with the first later accepted observation on 2009-05-17 and latest on 2026-11-07. Therefore 2009-04-28 is not the last price date in the Workbook; it is the first integration stop where the active group's session sequence exhausted the three-session stale-price allowance. This diagnostic does not infer that every date in the interval was an exchange trading session.

For the other eight instruments, the last accepted `holdings_history.price` date in the selected Workbook is 2026-11-03, 2026-11-04 or 2026-11-07, before the reported stop date. The selected workbooks do not contain later accepted closes after their stop dates.

### Separately identified repository compatibility defect and fix

The Provider already has a dedicated official daily-price path: `collectors/prices.py` fetches `ClosingPrice/GetClosingPriceDailyList`, persists `pClosing` in `trading_days`, and `exporters/excel.py` emits a `prices` worksheet with `p_closing`, raw-unadjusted basis, source endpoint, date fields and trading-status metadata. The legacy 47-file sample predates that worksheet and does not contain it.

Site's Workbook adapter previously read only `holdings_history.price`. This was a real interoperability gap for future Provider exports that include the authoritative daily-price sheet. It did not cause the current nine stops, because none of these nine Workbook files contains the sheet. The adapter now prefers the dedicated `prices` sheet when present, validates instrument/date/source/basis/status and positive close, deduplicates identical values, rejects conflicts and no-trade reference rows, and retains an explicitly warned legacy path for older files without the sheet.

Focused real-workbook adapter regression tests use synthetic `prices` sheets to prove the contract; they are labelled synthetic and do not claim that the current 47 workbooks have acquired new price history. The 47-file scope and three-session stale-price limit are unchanged.

### Outstanding evidence and legitimate next step

The code change makes Site compatible with the Provider's dedicated daily-price export, but this GitHub-only investigation has not inspected the live Provider SQLite database and has not run a collector or new export. It is therefore **not yet known** whether persisted `trading_days` contains the missing exact dates for any of the nine instruments. The next legitimate coverage step is a new, owner-approved export/workbook built from the already persisted Provider `trading_days` rows for these same canonical `ins_code` values and required historical dates, then rerun the exact-47-scope adapter tests with that new artifact explicitly authorized. Do not infer production availability or modify any production database.

Effective-dated historical sector membership remains unverified; complete verified cash-dividend history and reinvestment methodology remain unavailable; Total Return therefore remains blocked. Official benchmark methodology alignment and production DB identity are also outside this diagnostic.

### Current regression evidence

- Phase 3 checkpoint/resume and Workbook adapter tests passed on the price-sheet-compatible adapter in [run 48426223712](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48426223712): 24 Phase 1 engine, 22 Phase 0→2 integration, 15 Phase 2, 19 Phase 3 checkpoint/resume and 14 Workbook adapter tests (94 total).
- The updated exact-47 integration is [run 48426224057](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48426224057); its real-workbook calculation step was still in progress when this status section was drafted.
- The independent nine-instrument report run is [48428848757](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48428848757); the synthetic diagnostic tests passed. Its final JSON/CSV/Markdown artifact was still being produced at this update.

## Next implementation gate

The workbook adapter and checkpoint engine are implemented and covered by synthetic tests. The full four-series historical backfill must remain blocked until the designated dataset provides effective-dated group membership and a complete verified cash-dividend-per-share history, and until the 70 unmatched instruments are reconciled. The current snapshot map must not be used as if it were historical membership. Once those inputs are added to the designated dataset, run the deep audit, then start the all-group backfill with the checkpointed runner.

**Do not mark Phase 3 complete or publish historical sector indices on the basis of the synthetic checkpoint tests or current-sector snapshot mapping.**


## Historical targeted integration test on 48 workbooks (superseded)

Latest run: [GitHub Actions run 47437483034](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47437483034) — workflow succeeded. The machine-readable report is published as the `sector-index-phase123-47-real-data-report` artifact.

The historical manifest contained the 47 smallest XLSX files (by Git blob size) among the 102 XLSX files added in dataset commit `679ecac29ecf182da00c64c2400ef84664947ab2`, plus an extra explicitly designated 48th workbook `وسپهر3_7938050719939504.xlsx`. This 48-file test is retained as historical evidence only. The current exact-47 scope removes that extra workbook; the current manifest and Phase 0 TSV now pin the same 47 files.

| Measure | Result |
|---|---:|
| Selected workbooks | 47 / 47 |
| File-integrity failures | 0 |
| Workbook-structure failures | 0 |
| Workbooks mapped to a current sector code | 26 |
| Workbooks still missing a sector-code mapping | 21 |
| Sector groups exercised | 14 |
| Groups with all four complete series | 6 |
| Groups with Phase 1/Phase 3 valid-prefix equality | 8 |
| Groups with verified Phase 1–3 integration behavior | 14 |
| Unexpected integration errors | 0 |

For all 14 mapped groups, Phase 2 membership persistence and event adaptation passed. In the six groups with complete daily coverage, all four Phase 1 series matched the checkpointed Phase 3 series, including values, daily returns, divisors, weights, and active constituents; an exact rerun was idempotent.

The other eight groups contain sparse daily-price gaps. Phase 1 and Phase 3 stop at the same first gap. Phase 3 logs the error, writes no partial point for the failed date, does not advance the checkpoint, and resumes to the same failure without changing the committed prefix. The four series in the valid prefix were independently compared between Phase 1 and Phase 3 and matched in all eight groups.

| Group | First blocking date | Missing active instrument IDs |
|---|---|---|
| 27 | 2022-05-01 | `35445515321658835` |
| 31 | 2017-10-15 | `39481233087768672` |
| 32 | 2022-05-01 | `45641540066710190` |
| 34 | 2024-06-18 | `50185721305191887` |
| 44 | 2022-05-01 | `50039238182430288` |
| 56 | 2017-10-15 | `50580753680043015`; `53686258677793038` |
| 66 | 2019-01-30 | `63600824877528094` |
| 70 | 2019-01-30 | `32845891587040106`; `33691604510941113` |

The exact IDs and every incomplete session are recorded in the JSON artifact. No price was forward-filled or fabricated to force a pass.

The separate `instrument_classification.xlsx` file provides market/board classification (for example `cgrValCot`) but does not contain the industry group field `cSecVal`; therefore the 21 unmatched workbooks remain unresolved rather than being assigned guessed sectors. The run status is `PARTIAL_WITH_DATA_COVERAGE_LIMITATIONS`: software integration was verified for all 14 mapped groups, but complete index histories cannot be produced from this subset until missing price observations and the 21 sector mappings are reconciled.

This targeted test does not certify historical group membership or complete cash-dividend coverage. The production gates below remain in force.


## Historical 48-workbook integration rerun (not current acceptance)

The previous Phase 1–3 workflow used 48 workbooks and is outside the current authorized sample. Its prior evidence (including [run 47550644786](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47550644786)) is historical only and must not supersede the current exact-47 report. No further 48-file or 249-file run is authorized under the current task.


## Latest exact-47 Phase 1–3 real-workbook result (2026-12-09)

**Workflow:** [48396535206](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48396535206) — completed successfully on branch `own_index`, commit `4bdad85724594ef65f3ee6b27e63e7174da32a75`. The machine-readable artifact is `sector-index-phase123-47-real-data-report` (artifact ID `16334600584`).

This run supersedes the earlier exact-47 integration result for the current authorized scope. It checked out dataset commit `679ecac29ecf182da00c64c2400ef84664947ab2` and selected exactly the 47 smallest XLSX files pinned by the current manifest.

| Measure | Result |
|---|---:|
| Selected workbooks | 47 / 47 |
| Selected workbook bytes | 651,422,876 |
| File-integrity failures | 0 |
| Workbook-structure failures | 0 |
| Workbooks mapped to a current sector code | 47 / 47 |
| Unmapped workbooks | 0 |
| Conflicting workbook group metadata | 0 |
| Sector groups exercised | 20 |
| Groups completing all four series through Phase 1, 2 and 3 | 11 |
| Groups with valid-prefix Phase 1/3 comparison before a data block | 9 |
| Groups with verified Phase 1–3 integration behavior | 20 |
| Unexpected integration errors / warnings | 0 / 0 |

The separate TSETMC sector-resolution audit resolved 21 workbooks that were absent from the base sector reference by using explicit current `cSecVal/lSecVal` metadata. This is a current classification snapshot only; it does not establish effective-dated historical group membership.

Nine groups correctly stopped at the configured three-session stale-price limit. Phase 1 and Phase 3 stopped at the same missing active observation; Phase 3 wrote no point for the failed date, did not advance the checkpoint, and resumed idempotently. The blocking observations were:

| Group | Workbook / symbol | First blocking date |
|---|---|---|
| 27 | فجر2 — `33973158128384967` | 2026-11-10 |
| 29 | وتوشه3 — `32558370076411121` | 2026-11-10 |
| 31 | بكاب — `70219663893822560` | 2009-04-28 |
| 34 | ختور — `50185721305191887` | 2026-11-10 |
| 44 | جم2 — `10589770805157298` | 2026-11-10 |
| 54 | کپشیر — `57639364758870873` | 2026-11-11 |
| 56 | وسپه3 — `15395217608228230` | 2026-11-09 |
| 66 | ملت — `13611044044646901` | 2026-11-10 |
| 70 | ثامان3 — `33691604510941113` | 2026-11-10 |

The workflow conclusion `success` means the controlled integration and fail-closed assertions passed. The report conclusion is still `PARTIAL_WITH_DATA_COVERAGE_LIMITATIONS`: these nine group histories are not complete across the selected input horizon.

The run explicitly reports `historical_membership_verified=false` and `complete_cash_dividend_history_verified=false`. Its dividend fixture is synthetic and only proves the Phase 1/2/3 integration path; it does not certify actual dividends or production Total Return. This run is not production-data validation and does not authorize a full backfill or publication.

---

## Current exact-47 workbook acceptance scope (2026-12-09)

The only authorized workbook set is the 47-file manifest `tests/fixtures/sector_index_phase123_47_manifest.json` (dataset commit `679ecac29ecf182da00c64c2400ef84664947ab2`). The Phase 0 TSV manifest is now generated from those same 47 entries; the two manifests must remain identical by filename and expected size. The previously appended 48th workbook is excluded. The Phase 1–3 workflow asserts exactly 47 files and uploads a 47-file report. The current 47-file result remains a controlled dataset integration test, not production coverage, historical membership certification, or dividend verification.
