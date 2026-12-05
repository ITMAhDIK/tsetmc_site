# Phase 2 Acceptance Report

## Execution identity

- Repository: `ITMAhDIK/tsetmc_site`
- Exclusive branch: `database-optimizer`
- Source commit verified by CI: `3972405fe9bd8d2c6a08447e134e07a3ba80ca08`
- GitHub Actions workflow: **Python tests**, run #2142
- Run: https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47551890364
- Job: `pytest` — **SUCCESS**
- Full repository suite: **634 passed, 5 skipped**

## Acceptance status

**AUTOMATED CI: PASS. OVERALL: CONDITIONAL PASS.**

The complete automated test suite, including Analytics/PostgreSQL integration, migrations, a legacy-data migration fixture and repository-wide service integration tests, passed. Real-browser and actual frontend performance gates remain unverified because the inspected workflow has no browser automation runner and no real UI performance test.

## Acceptance matrix

| Criterion | Evidence | Status |
|---|---|---|
| Semantic event contract | Phase 2 specification and identifier registry | PASS — automated tests |
| Backend event allowlist and strict validation | Server registry and validator | PASS |
| Event-specific metadata key restrictions | Server and SDK allowlists | PASS |
| Stable page/tab/panel/target/container IDs | Registry and SDK | PASS — automated tests |
| Default tab vs explicit user selection | React lifecycle adapter and SDK tests | PASS — automated tests |
| Search without query text | SDK creates interaction ID and never reads the input value | PASS — automated tests |
| Market filter/sort/search/pagination instrumentation | Explicit Market adapters | PASS — automated tests |
| Advanced Screener apply/export instrumentation | Explicit filter and export adapters | PASS — automated tests |
| Export start/outcome correlation | Shared interaction ID | PASS — automated tests |
| Sanitized empty/error state | Fixed target and reason codes | PASS — automated tests |
| Main-page and nested chart scroll attribution | `page_main`, `stock_chart_container`, `stock_ownership_chart_container` | PASS — SDK tests |
| Phase 1 event-time and idempotency compatibility | Additive schema and conditional canonical-hash extension | PASS — migration/integration tests |
| Consent and Identity boundaries | Existing SDK/Identity controls retained | PASS — automated integration tests |
| PostgreSQL migration/persistence | Fresh three-migration DB and legacy DB upgrade fixture | PASS |
| Complete repository suite | GitHub Actions run #2142 | PASS — 634 passed, 5 skipped |
| Real-browser tests | No runner found in inspected workflow | NOT RUN |
| Actual UI performance | Not measured | NOT RUN |
| Production-scale/soak benchmark | Not run | NOT RUN |

## Coverage limitations

- Portfolio, Investor History, Watchlist, Account and Admin receive route lifecycle tracking only; their detailed controls are not yet semantically instrumented.
- Advanced Screener is embedded in Shareholders; it is not a separate top-level route.
- No Investor Network or Investor Relationship route is mounted in the inspected frontend. This work does not implement or modify the Investor Network service.
- `loading_timeout` and `form_validation_error` remain deferred because no explicit timeout/validation state contract was found.
- Chart hover/drawing, horizontal scroll and content-bearing table interactions are intentionally not instrumented.
- Real-browser and actual frontend performance tests were not run.

## Benchmark interpretation

The CI ingestion benchmark used five synthetic scenarios with 1,000 events each on a disposable PostgreSQL 16.16 database. Throughput ranged from 66.99 events/s for one-event requests to 2,281.94 events/s for duplicate-heavy batches. These results are environment-specific engineering baselines, not production capacity claims.

## Phase 3 readiness

The automated backend, migration, SDK and repository CI gates required for Phase 3 consumption of the semantic raw event stream have passed. Browser-level behavior, broader page coverage and production performance remain explicit follow-up gates. Phase 2 does not implement a Journey Timeline, loop detection, friction scoring or a feature store.

## Branch policy

All Phase 2 implementation and report updates target `database-optimizer`. No PR was created and no merge to the default branch was performed.
