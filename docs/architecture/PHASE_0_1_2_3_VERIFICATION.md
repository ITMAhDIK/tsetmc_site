# Cross-phase verification — Phases 0, 1, 2 and 3

Branch: `fix/backend-stabilization`

## Test strategy

The focused GitHub Actions workflow runs the Phase 0 API-contract and route
characterization tests, Phase 1 dispatcher and real HTTP-handler tests, Phase 2
worker/process-lock tests, and Phase 3 Market Data repository/API/dispatcher
tests. The PostgreSQL-backed cross-service test uses separate disposable
Identity and Commerce databases and a temporary SQLite Market Data source and
Sidecar.

The Phase 3 fixtures verify the MarketService composition and dependency
wiring, readiness gate, response fields, symbol normalization and 404 behavior,
cache behavior, sorting/filtering/paging, historical stock read model, daily
OHLCV fallback, and dispatcher-to-service routing.

The Phase 0–2 integration tests verify CLI-to-worker wiring, the shared
per-sidecar lock, failure propagation, worker exit status and HTTP route
compatibility. The three-service integration verifies Identity session
introspection, Commerce user projection/entitlements, and independent,
read-only Market Data reads.

## Latest verification on fix/backend-stabilization

GitHub Actions workflow:
[Backend Phases 0-3 Integration — run 47440385200](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47440385200)

- Phase 0–2 contract, HTTP and worker integration: **377 passed**.
- Phase 3 Market Data and three-service integration: **48 passed**.
- Total focused verification: **425 passed, 0 failed**.

The workflow completed successfully on commit
`80ac166c4a05c377457763efd975d35e6ec4f996`.

## Safety boundaries

No production database, sidecar, running server or deployment is accessed.
PostgreSQL databases and SQLite source/Sidecar fixtures are disposable CI
resources. The source fixture is opened through the same read-only connection
helper used by the app. No production market data is mutated.

## Gate before Phase 4

Phase 4 must not start until the complete repository test suite is green on
this branch. The focused Phases 0–3 workflow is an additional gate, not a
replacement for the full repository suite.
