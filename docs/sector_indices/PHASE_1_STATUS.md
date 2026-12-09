# Phase 1 — Calculation Engine and Phase 0/1/2 Integration Status

**Branch:** `own_index`  
**Status:** Core engine and Phase 0/1/2 integration tested; production data acceptance remains deferred.  
**Production database validation:** Deferred for later joint review.

## Implemented

- Independent `sector_index_service`, separate from Investor Network.
- Four independent series: cap/equal × price/total-return.
- Effective-dated constituent models, corporate-action models, divisor helpers, and SQLite repositories.
- Monthly equal-weight reset with weight drift between resets.
- Point-in-time share-count loading from the latest dated `company_daily` observation on or before each price date.
- Strict SQLite adapter from Phase 0 source tables into Phase 1 domain objects.
- Reference-only instruments are not added to the live calculation universe.
- Missing price history, duplicate prices, missing historical shares, ambiguous share-count actions, unmapped action types, and incomplete dividend source contracts fail closed.
- Separate `dividends` / `cash_dividends` sources are supported when amount, effective/ex-date, and verification fields are available.
- Daily calculation rebuilds from the common base date, rejects empty history, and no longer resets the base on a short daily window.
- `run_loaded_calculation()` persists all four index series and all daily constituent-weight snapshots in one explicit SQLite transaction; rollback is tested in autocommit mode.
- SQLite reads use read-only mode and preserve access to committed WAL data.

## Latest test evidence

[Phase 0/1/2 integration workflow — run 47423795632](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47423795632)

- Phase 0 audit tests: **5 passed**
- Phase 1 engine/repository tests: **19 passed**
- Phase 0 → Phase 2 end-to-end integration tests: **20 passed**
- Phase 2 membership/event tests: **13 passed**
- Total in this workflow: **57 tests passed, 0 failed**
- Compile step passed.

The separate Phase 0 workflow historically revalidated 48 workbook files in [run 47415885248](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47415885248). That run predates the current exact-47 scope and is not current sample acceptance; see `PHASE_0_STATUS.md` for the 2026-12-09 sample correction.

## Known limitations before production use

1. The adapter prefers Phase 2 effective-dated membership when available. The current sector snapshot remains an explicitly labelled fallback only when no Phase 2 membership history has been recorded.
2. Structural dividend-source readiness does not prove complete historical dividend coverage or correct ex-date semantics.
3. IPO, removal, rights-issue, and full constituent-turnover divisor transitions still need their own formal methodology and tests.
4. Suspension/stale-price policy is fail-closed, not yet configurable.
5. The daily job recalculates the complete history from the common base date; incremental stateful calculation is not implemented.
6. Final production SQLite audit and full-universe validation remain deferred.

A green integration test proves the Phase 0 → Phase 1 contract for the tested SQLite schema and scenarios. It is not a production-data certification.


## Current workbook scope

Phase 1 workbook validation is restricted to the exact 47 files pinned in the current manifest. Previous 48-file evidence is retained for historical traceability only; the full 249-file workflow is not authorized for automatic or manual execution as part of the current task.
