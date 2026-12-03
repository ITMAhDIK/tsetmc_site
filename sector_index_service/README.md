# Sector Index Service — Phase 1

Independent calculation service for four sector-index variants. The service owns only its derived index database; Market Data, instrument identity and original event sources remain read-only inputs.

## Four independent series

| Internal ID | Weighting | Return basis |
|---|---|---|
| sector_cap_price | Market capitalization | Price return |
| sector_equal_price | Equal weight | Price return |
| sector_cap_total_return | Market capitalization | Total return |
| sector_equal_total_return | Equal weight | Total return |

All four series use the same group base date and base value (default **1000**). Price and total-return values are stored as distinct index IDs and rows; one is never renamed or relabelled as the other.

## Calculation policy

- Market-cap price: index = aggregate_market_value / divisor, with market_value = close × shares_outstanding.
- Divisor adjustment neutralizes constituent additions/removals and non-split share-count changes. Split/stock-dividend ratios convert the ex-date price into old-share units before divisor comparison.
- Equal weight: arithmetic mean of constituent daily returns. Monthly rebalance takes effect after the close of the first observed session in the new month; that session's return uses prior-close weights.
- Total return: each constituent's gross return includes cash dividend per share on its effective/ex-date and explicit split/stock-dividend unit ratios. Dividends are assumed reinvested at that session's close.
- A generic share_change event is not treated as a split or a dividend. Unverified actions are rejected.
- Missing active-constituent close or shares data fails closed. No zero substitution or forward-fill is performed.

The calculator expects normalized Gregorian daily closes, dated shares outstanding, effective-dated constituents and typed/verified corporate actions. The test-data workbook adapter uses same-date valid price rows and company-history shares; it does not treat the holdings register as complete shareholder coverage.

## API

- GET /healthz, GET /readyz
- GET /api/v1/sector-indices?group_code=...
- GET /api/v1/sector-indices/{group_code}:{variant}/history?start_date=&end_date=&limit=
- GET /api/v1/sector-indices/{group_code}:{variant}/constituents?as_of=

The API opens the service database in SQLite read-only/query-only mode. Calculation jobs are the only writers.

## Run locally

Install fastapi, uvicorn, and pytest. Import the app with:

uvicorn sector_index_service.api:app --host 0.0.0.0 --port 8000

Set SECTOR_INDEX_DB_PATH to the service-owned SQLite file. The historical and daily jobs accept normalized observations and constituent/action models; source-database integration and production deployment are deliberately separate follow-up work.

## Focused test-data validation

The GitHub Actions workflow checks out ITMAhDIK/tsetmc-affinity-test-data and runs the pure calculation tests plus a read-only real-workbook smoke test. That repository contains 147 instrument workbooks and a classification workbook. Its corporate_actions rows are not automatically mapped to split/dividend types because source metadata does not establish those semantics.
