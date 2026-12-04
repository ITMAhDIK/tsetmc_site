# Phase 3 — Historical Sector Index Backfill

**Branch:** `own_index`  
**Status:** Incremental calculation and checkpoint/resume engine implemented; designated-dataset audit completed. Full historical backfill is intentionally blocked until the source-history gaps below are resolved.

## Implemented

- `sector_index_service/engine/incremental_calculator.py` calculates a single trading session from a persisted prior state. The state contains the previous session's closes and issued shares, active constituents, index level, constituent weights, and equal-weight rebalance key.
- `sector_index_service/repositories/backfill_checkpoint_repository.py` stores per-group/per-series/per-date checkpoints and an idempotent error ledger.
- `sector_index_service/jobs/checkpointed_backfill.py` runs the four series one trading date at a time.
- `sector_index_service/adapters/workbook_dataset_adapter.py` reads the designated XLSX dataset in read-only mode, deduplicates repeated same-day prices, requires `price_date == date_gregorian`, reconciles exact-date issued shares, rejects conflicting values, and does not forward-fill missing prices or shares. It labels the available group map as a current snapshot, not historical membership.
- Each date's four index points, four constituent-weight snapshots, and four checkpoint states are persisted in one `BEGIN IMMEDIATE` transaction. A failure rolls back the complete date bundle.
- A cumulative input fingerprint is stored at every checkpoint. Appending later dates preserves the existing prefix fingerprint and resumes after the last completed date.
- A changed historical prefix is rejected by default. A caller must supply `rebuild_from_date`; the runner verifies that the prefix before that date is unchanged before deleting/rebuilding the affected suffix.
- Existing index points without checkpoints cannot be silently treated as resumable; an explicit rebuild is required.
- The runner refuses to create the four-series bundle unless the caller explicitly certifies both effective-dated historical membership and complete verified dividend history. Both readiness flags default to false.

## CI verification

Latest Phase 3 workflow: [run 47427265255](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47427027415) — success.

- Phase 1 engine regression: 19 tests passed.
- Phase 0→Phase 2 integration regression: 20 tests passed.
- Phase 2 membership/events: 13 tests passed.
- Phase 3 checkpoint/resume: 10 tests passed.
- Phase 3 workbook adapter: 5 tests passed.

Total in the Phase 3 workflow: 67 tests passed.
- Compile step passed.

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
