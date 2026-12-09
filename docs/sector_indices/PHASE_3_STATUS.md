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

Latest Phase 3 workflow: [run 47550644794](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47550644794) — success.

- Phase 1 engine regression: 24 tests passed.
- Phase 0→Phase 2 integration regression: 20 tests passed.
- Phase 2 membership/events: 15 tests passed.
- Phase 3 checkpoint/resume: 18 tests passed.
- Phase 3 workbook adapter: 12 tests passed.

Total in the Phase 3 workflow: 89 tests passed.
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
