# Phase 1 — Calculation Engine and Integration Status

**Branch:** `own_index`  
**Status:** Core engine and Phase 0 handoff implemented; isolated CI tests pass.  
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
- Daily calculation rebuilds from the common base date and atomically replaces the stored series; it no longer resets the base on a short daily window.
- SQLite reads use read-only mode and preserve access to committed WAL data.

## Latest test evidence

[Phase 1 + integration workflow — run 47415915326](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47415915326)

- Phase 0 audit tests: **5 passed**
- Phase 1 engine/repository tests: **16 passed**
- Phase 0 → Phase 1 integration tests: **10 passed**
- Total in this workflow: **31 tests passed, 0 failed**
- Compile step passed.

The separate Phase 0 workflow also revalidated all 48 selected workbook files successfully: [run 47415885248](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47415885248).

## Known limitations before production use

1. The adapter currently uses the available sector classification as a **current snapshot**; it does not reconstruct historical group changes.
2. Structural dividend-source readiness does not prove complete historical dividend coverage or correct ex-date semantics.
3. IPO, removal, rights-issue, and full constituent-turnover divisor transitions still need their own formal methodology and tests.
4. Suspension/stale-price policy is fail-closed, not yet configurable.
5. The daily job recalculates the complete history from the common base date; incremental stateful calculation is not implemented.
6. Final production SQLite audit and full-universe validation remain deferred.

A green integration test proves the Phase 0 → Phase 1 contract for the tested SQLite schema and scenarios. It is not a production-data certification.
