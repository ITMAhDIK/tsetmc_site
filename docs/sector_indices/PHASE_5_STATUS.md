# Phase 5 — Storage and API

**Branch:** `own_index`  
**Scope:** durable SQLite read model and frontend-independent, read-only HTTP API.

## Storage

- `sector_indices`: stable index identity, sector, series type, return type, base value/date, status, weighting and methodology fields.
- `sector_index_daily`: daily close, daily/cumulative return, market capitalization, constituent count, advancing and declining counts.
- `sector_index_constituents`, `sector_index_constituent_weights`, and `sector_index_events`: effective-dated membership, daily weights and event history, reusing the Phase 2 schema.
- The Phase 1/3 `IndexRepository` writes the API read model in the same SQLite transaction. Existing engine tables remain for backward compatibility. Primary keys make reruns idempotent.
- Daily market cap and breadth are written only when calculated from constituent observations; unknown base-day breadth remains NULL rather than fabricated.

## HTTP API

All endpoints are GET-only and return JSON:

- `GET /api/v1/sector-indices` — list/filter active index definitions and latest metrics.
- `GET /api/v1/sector-indices/{sector_code}` — all four series definitions and latest values for a sector.
- `GET /api/v1/sector-indices/{sector_code}/history` — date-filtered history; accepts `index_type`, `from`, `to`, `limit`.
- `GET /api/v1/sector-indices/{sector_code}/constituents` — point-in-time active members and their actual daily weights; accepts `date` and `index_type`.
- `GET /api/v1/sector-indices/compare` — 2–20 comma-separated `sector_codes`, required common `base_date`, optional `to`, `index_type`; returns percentage-return series and common trading dates.
- `GET /api/v1/sector-indices/rankings` — 5-, 20-, and 60-trading-observation returns, optionally as of `date`.

Compare semantics are strict: every sector must have an observation on the exact requested base date. Returns are calculated as `(close / base_close - 1) * 100`. The API separately reports the intersection of dates shared by all series; it does not fill missing dates or forward-fill values.

## Error and security behavior

- Invalid filters and dates return HTTP 422.
- Missing sector/series returns HTTP 404.
- Public read-only mode permits these GET routes but rejects all write methods.
- No calculation, mutation, or frontend code runs inside the API layer.
- The API reads from the configured SQLite sidecar; production must point the index writer and API reader at the same database file.

## Verification

The full Phase 0–5 GitHub Actions workflow passed on `own_index`: [run 47525170401](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47525170401). Results: Phase 0 = 5, Phase 1 engine/integration = 40, Phase 2 = 13, Phase 3 = 12, Phase 4 = 14, Phase 5 = 8, existing API contract/public-read-only regressions = 75; **167 passed, 0 failed**.

The run verifies the phases sequentially against synthetic/controlled SQLite fixtures. It does not certify full production-database readiness or resolve Phase 0's previously documented live-data coverage limitations. The separate 47-workbook Phase 1–3 run was still processing its real-workbook integration step when this status was recorded.

Run `python -m pytest -q tests/test_sector_index_phase5_api.py` for Phase 5 storage/API integration. The Phase 0–5 workflow reruns all targeted suites in sequence and also verifies the pre-existing API route contract and public read-only policy. Legacy Phase 1 history is migrated once during writer initialization; read-only HTTP requests do not perform schema migrations or writes.
