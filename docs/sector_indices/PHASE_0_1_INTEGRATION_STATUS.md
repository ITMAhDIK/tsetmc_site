# Phase 0 → Phase 1 → Phase 2 Integration Report

**Branch:** `own_index`  
**Latest synthetic integration workflow:** [47423795632](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47423795632)  
**Result:** **PASS for the tested source contract and scenarios.**

## What the integration test does

1. Creates a SQLite source fixture using the Phase 0 source-table contract.
2. Runs the real Phase 0 `audit_database()` function against it.
3. Checks the Phase 0 `phase1_input_contract` readiness declaration.
4. Passes that audit report into the Phase 1 SQLite adapter.
5. Loads point-in-time prices, total shares, current sector membership, and verified corporate actions.
6. Calculates all four independent index series.
7. Persists and reloads all four series through the Phase 1 SQLite repository.
8. Uses effective-dated Phase 2 membership in preference to the current group snapshot, and verifies a group exit changes the active basket and reported weights on the correct date.
9. Loads Phase 2 corporate events into the Phase 1 calculation engine and verifies capital-action and cash-dividend effects in the appropriate return series.
10. Applies suspension/resumption events and verifies that the fail-closed stale-price policy blocks calculation during a halt.
11. Persists all four index series and daily constituent weights through `run_loaded_calculation()` in one explicit SQLite transaction; an injected failure in weight persistence rolls back the entire bundle, including under SQLite autocommit mode.
12. Stores identical series codes for different groups under distinct canonical keys and migrates legacy group-agnostic keys without losing points.

The Phase 0 audit report now also exposes structural readiness for Phase 2 membership history, event log, and daily weight tables; incomplete Phase 2 table schemas are rejected before calculations.

## Problems found and fixed

- Reference-only IDs could have been included as index constituents. The adapter now uses the reference only to classify IDs already present in source tables.
- Share-count matching could be ambiguous. The adapter now uses the latest dated total-share record on or before each price date; it never looks forward.
- A group member with no price history could have been silently omitted. The adapter now fails with the missing instrument IDs.
- Duplicate daily prices and missing point-in-time shares now fail closed.
- A capital/share-count action without old and new total-share values is rejected instead of guessed.
- Unverified corporate actions are rejected by the engine.
- Unknown corporate-action labels block the guarded four-series calculation instead of being silently ignored.
- An incomplete cash-dividend source blocks four-series publication, preventing a price-only series from being mislabeled as total return.
- Separate verified `dividends` and `cash_dividends` tables are supported; matching rows are deduplicated by instrument/date, while unmatched corporate-action dividends are retained if the separate source is partial. A Phase 2 event alone no longer upgrades an incomplete dividend source to ready.
- Daily calculation previously recalculated a short input window from 1000. It now requires complete non-empty history from the common base date. The new loaded-input pipeline atomically replaces all four series and all daily weight snapshots in one transaction.
- Backfill replacement is atomic: a failed insert rolls back the deletion of the previous series.
- SQLite read connections changed from immutable mode to ordinary read-only mode to avoid ignoring committed WAL contents.
- Group-agnostic index storage keys could overwrite one group's series with another's. The repository now uses `sector:{group_code}:{series_code}` keys and transactionally migrates legacy keys.

## Test coverage

| Test suite | Result |
|---|---:|
| Phase 0 synthetic SQLite audit | 5 passed |
| Phase 1 engine and repositories | 19 passed |
| Phase 0 → Phase 2 end-to-end integration | 20 passed |
| Phase 2 membership and event tests | 13 passed |
| Historical real-workbook run (not current acceptance) | 48 files schema-validated |

Integration cases include as-of share counts, reference-only exclusion, missing prices, duplicate prices, missing shares, verified and unverified actions, incomplete and separate dividend sources, partial dividend-source reconciliation, unmapped action types, effective-dated membership, group exit, event-driven return effects, suspension fail-closed behavior, four-series calculation, atomic index/weight persistence, and rollback under autocommit.

## Remaining boundaries

- The tested SQLite database is a controlled fixture, not the live production database.
- That historical 48-workbook sample was revalidated for readability/schema, but is outside the current exact-47 validation scope. It does not by itself provide the complete daily closing-price series needed to calculate the sector indices.
- Current sector classification is used as a snapshot; historical group membership is not inferred.
- Divisor methodology for IPOs, removals, rights issues, and full basket turnover still needs further implementation and validation.
- Full production data coverage and dividend completeness are not certified by structural tests.


## Real-data cross-phase validation — 47 newly uploaded workbooks

The additional Phase 1–3 integration run is [47437483034](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47437483034) and succeeded. Its report artifact is named `sector-index-phase123-47-real-data-report`.

- The 47 smallest workbooks from the 102 newly added XLSX files were selected by Git blob size and pinned in `tests/fixtures/sector_index_phase123_47_manifest.json`.
- All 47 file hashes, workbook sheets, and required price/share headers validated.
- 26 workbooks matched the current `cSecVal` sector reference; 21 did not. The separate classification workbook only contains market/board classification, not `cSecVal`, so no group codes were guessed.
- Fourteen mapped groups were exercised. Phase 2 membership persistence and event adaptation passed in all fourteen.
- Six groups completed all four series; full Phase 1 and Phase 3 outputs matched, including index values, daily returns, divisors, weights, and active constituents. Exact reruns were idempotent.
- Eight groups had one or more missing active-constituent price observations. For each, Phase 1 and Phase 3 identified the same first gap; Phase 3 logged the error, persisted no point on the failed date, kept the last valid checkpoint, and resumed idempotently. Phase 1 and Phase 3 also matched across all four series up to the last valid date.
- There were zero workbook-integrity failures, zero workbook-structure failures, and zero unexpected cross-phase integration errors.

The overall report is `PARTIAL_WITH_DATA_COVERAGE_LIMITATIONS`, not a production pass. Missing price observations and the 21 unresolved sector mappings remain source-data blockers. Historical membership and complete verified cash-dividend coverage are still not certified by this test.


## Current exact-47 Phase 1–3 real-data result (2026-12-09)

The current exact-47 workflow is [48396535206](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/48396535206), on `own_index` commit `4bdad85724594ef65f3ee6b27e63e7174da32a75`. It completed successfully and uploaded artifact `sector-index-phase123-47-real-data-report` (artifact ID `16334600584`). This result supersedes the earlier 47-file run described above for the current authorized sample.

- Exactly 47 workbooks (651,422,876 bytes) were checked from dataset commit `679ecac29ecf182da00c64c2400ef84664947ab2`.
- File-integrity failures: 0. Workbook-structure failures: 0.
- All 47 workbooks were mapped to a current sector code; there were 0 unmapped workbooks and 0 conflicting metadata records.
- The 47 instruments exercised 20 current sector groups. The sector-resolution audit used explicit current TSETMC `cSecVal/lSecVal` metadata to resolve 21 instruments previously absent from the base reference. This is not historical membership evidence.
- Eleven groups completed all four series through the Phase 1/2/3 pipeline. Nine other groups passed the Phase 1/3 valid-prefix comparison and correctly failed closed at a stale-price gap exceeding the three-session limit.
- Phase 2 persistence/event adaptation and checkpoint safety were verified for all 20 groups. Failed sessions produced no partial index point and did not advance their checkpoints; retry/resume was idempotent.
- Unexpected integration errors and warnings: 0.

The overall result remains `PARTIAL_WITH_DATA_COVERAGE_LIMITATIONS`, not a production pass. The report explicitly leaves historical membership and complete verified cash-dividend history unverified. The synthetic dividend fixture is integration-only and does not support real Total Return publication.

For the exact blocking symbols, dates and price-coverage percentages, see the current run table in `PHASE_3_STATUS.md`. The older run [47437483034](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47437483034) and its 26-mapped/21-unmapped counts are historical and must not be used as the current exact-47 result.

---

## Current authorized sample correction (2026-12-09)

The current owner-authorized selection is exactly 47 files: the first 47 entries of `tests/fixtures/sector_index_phase123_47_manifest.json`, also materialized in `tests/fixtures/sector_index_phase0_workbooks.tsv`. The earlier appended `وسپهر3_7938050719939504.xlsx` is excluded. Prior 48-file workflows and reports remain historical evidence only and must not be presented as acceptance for the current request. The new 47-file workflow must be used for current workbook validation.
