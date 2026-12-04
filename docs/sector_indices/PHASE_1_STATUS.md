# Phase 1 — Implementation Status

**Branch:** `own_index`  
**Status:** **Core engine implemented; isolated CI validation passed.**  
**Final full-dataset/live-database validation:** intentionally deferred for later joint review, as requested.

## Implemented

- Independent `sector_index_service` package; no Investor Network dependencies.
- Immutable index, constituent, and corporate-action models.
- Four independent outputs: capitalization/equal-weighted × price/total-return.
- Market capitalization and prior-session cap weights.
- Monthly equal-weight reset with weight drift between resets; one-off reset on effective membership changes.
- Cash-dividend treatment for total return and split/share-multiplier normalization.
- Verified-action requirement; missing, stale, duplicate, or invalid active observations fail closed.
- Divisor calculation trace for capitalization-weighted price indices.
- SQLite repositories for index definitions, daily points, and effective-dated membership.
- Historical backfill and daily calculation orchestration entry points.
- Python API and series serialization.

## Test evidence

GitHub Actions workflow: [Sector Index Phase 1 — run 47413870359](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47413740224)

- Tested commit: `e7c69451fbd3ad9930e44ac94a1f31ca96308611`
- Python compile step: passed.
- Unit/integration tests: **14 passed, 0 failed**.
- Test scope: controlled synthetic fixtures and in-memory SQLite. No final production database was loaded.

The earlier 48-workbook sample validation remains available in the Phase 0 report and is part of the project dataset sample; the full dataset review is not being repeated in this phase.

## Remaining before production use

1. Explicit, separately tested divisor transitions for IPOs, removals, rights issues, and full constituent turnover.
2. Configurable suspension/stale-price policy.
3. Verified, point-in-time corporate-action and dividend source mapping.
4. Historical group membership and share-count provenance adapters.
5. Production data adapter and final full-dataset review, to be done later with the user.

A green isolated test run confirms the implemented contracts under the tested cases; it does not certify production index publication.
