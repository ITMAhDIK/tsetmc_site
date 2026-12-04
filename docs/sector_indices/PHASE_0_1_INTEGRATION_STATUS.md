# Phase 0 → Phase 1 Integration Report

**Branch:** `own_index`  
**Latest integration workflow:** [47415915326](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47415915326)  
**Result:** **PASS for the tested source contract and scenarios.**

## What the integration test does

1. Creates a SQLite source fixture using the Phase 0 source-table contract.
2. Runs the real Phase 0 `audit_database()` function against it.
3. Checks the Phase 0 `phase1_input_contract` readiness declaration.
4. Passes that audit report into the Phase 1 SQLite adapter.
5. Loads point-in-time prices, total shares, current sector membership, and verified corporate actions.
6. Calculates all four independent index series.
7. Persists and reloads all four series through the Phase 1 SQLite repository.

## Problems found and fixed

- Reference-only IDs could have been included as index constituents. The adapter now uses the reference only to classify IDs already present in source tables.
- Share-count matching could be ambiguous. The adapter now uses the latest dated total-share record on or before each price date; it never looks forward.
- A group member with no price history could have been silently omitted. The adapter now fails with the missing instrument IDs.
- Duplicate daily prices and missing point-in-time shares now fail closed.
- A capital/share-count action without old and new total-share values is rejected instead of guessed.
- Unverified corporate actions are rejected by the engine.
- Unknown corporate-action labels block the guarded four-series calculation instead of being silently ignored.
- An incomplete cash-dividend source blocks four-series publication, preventing a price-only series from being mislabeled as total return.
- Separate verified `dividends` and `cash_dividends` tables are supported; a separate dividend source takes precedence over cash-dividend rows duplicated in `corporate_actions`.
- Daily calculation previously recalculated a short input window from 1000. It now requires complete history from the common base date and atomically replaces the stored series.
- Backfill replacement is atomic: a failed insert rolls back the deletion of the previous series.
- SQLite read connections changed from immutable mode to ordinary read-only mode to avoid ignoring committed WAL contents.

## Test coverage

| Test suite | Result |
|---|---:|
| Phase 0 synthetic SQLite audit | 5 passed |
| Phase 1 engine and repositories | 16 passed |
| Phase 0 → Phase 1 integration | 10 passed |
| Selected real workbook sample | 48 files schema-validated |

Integration cases include as-of share counts, reference-only exclusion, missing prices, duplicate prices, missing shares, verified and unverified actions, incomplete and separate dividend sources, unmapped action types, four-series calculation, and SQLite persistence.

## Remaining boundaries

- The tested SQLite database is a controlled fixture, not the live production database.
- The 48 workbook sample is part of the selected project dataset and was revalidated for readability/schema. It does not by itself provide the complete daily closing-price series needed to calculate the sector indices.
- Current sector classification is used as a snapshot; historical group membership is not inferred.
- Divisor methodology for IPOs, removals, rights issues, and full basket turnover still needs further implementation and validation.
- Full production data coverage and dividend completeness are not certified by structural tests.
