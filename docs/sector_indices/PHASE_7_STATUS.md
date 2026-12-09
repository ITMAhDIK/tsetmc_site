# Phase 7 — Advanced Sector Analytics

Branch: `own_index`

## Scope

Phase 7 adds the analytical read service and API-backed dashboard metrics. It does not change the four index calculation formulas or introduce any Investor Network dependency.

Endpoint:

`GET /api/v1/sector-indices/analytics?index_type=sector_cap_price&window=20`

Supported index types are the four Phase 1 series. Supported volatility/relative-strength windows are 5, 20, 60, 120, and 240 trading observations. Momentum rankings are always reported for 5, 20, and 60 trading observations.

## Metric definitions

1. **Market Breadth** — advancing, declining, and unchanged counts from the persisted per-constituent daily simple returns in the latest engine point. Missing or invalid constituent returns are not treated as unchanged. The response includes observed count, active constituent count, and coverage percentage.
2. **Advance/Decline** — advancing count divided by declining count. It is null when no declining constituents are observed; it is not represented as infinity.
3. **Concentration Index** — contribution per constituent is its applied previous-period index weight multiplied by its daily simple return. The concentration statistics normalize only positive contributions: top-1 share, top-5 share, and HHI. Negative contributors are not silently netted against positive contributors. Coverage count and top contributors are returned.
4. **Momentum Ranking** — `(close[t] / close[t-n] - 1) × 100` for n = 5, 20, and 60 actual stored trading observations. Insufficient histories are omitted from the ranking.
5. **Volatility Ranking** — sample standard deviation of the most recent n valid daily simple returns; annualized as `daily_stddev × sqrt(252)`. At least 20 valid daily returns are required. If a shorter window such as 5 is requested, the most recent 20 valid returns are used and both requested and effective windows are returned explicitly. The ranking is high-to-low.
6. **Drawdown** — current drawdown and maximum drawdown are calculated from the full stored index history, relative to the running historical peak. Maximum drawdown returns the actual peak and trough dates for the drawdown event.
7. **Relative Strength** — sector total-return growth divided by official market total-return growth over the same exact common dates, minus one. The initial benchmark contract is `market_total_return`. Price-return sector series are deliberately not compared to a total-return market benchmark.
8. **Sector Rotation** — uses market-relative strength at the selected window and the change in that same window's relative strength over the prior five trading observations. The sign of relative strength and its momentum change assign Leading, Weakening, Lagging, or Improving. If either measurement is unavailable, the quadrant is null.

## Benchmark provenance and data gate

- `MarketBenchmarkRepository` creates the benchmark storage schema as part of writer-side `IndexRepository.initialize()`.
- Official benchmark history must be loaded through `replace_official_total_return_history()`, with source set to `tsetmc_official`, HTTPS TSETMC-domain source URLs for the file and every observation, a methodology identifier, unique ISO dates, and finite positive close values.
- The importer validates source metadata, duplicate dates, values, and minimum history length before replacing existing rows transactionally.
- Imported benchmark data remains `pending_methodology_alignment` by default. Relative Strength and market-relative Sector Rotation remain unavailable until an explicit `certify_methodology_alignment()` action records an official TSETMC methodology reference and activates the benchmark. This preserves the still-open Phase 4 methodology-alignment gate; Phase 7 does not waive it.
- The repository does **not** invent or download official market-index observations. No official benchmark history was present in the inspected `own_index` read model when Phase 7 was implemented. Therefore Relative Strength and market-relative Sector Rotation correctly return `status=unavailable` until verified data is imported and the methodology gate is explicitly certified.
- The source URL/domain check is a provenance guard, not a cryptographic proof that a supplied file is authentic. The operator must verify the downloaded reference file and methodology before import and before certification.
- No cross-sectional median or sample series is used as a fallback for Relative Strength.

## Storage/API behavior

- Analytics reads the existing engine point metadata and Phase 5 daily read model.
- Benchmark schema creation is writer-side only. Read-only API requests do not create or migrate tables.
- If the benchmark migration is not yet applied, analytics returns an explicit unavailable status instead of a 500 error.
- The new endpoint is GET-only and is permitted by the existing public read-only route policy.
- Drawdown reads the full stored history; it is not truncated to the dashboard's chart limit.

## UI

The Phase 6 dashboard now includes:
- per-group Market Breadth, Advance/Decline, concentration, volatility, drawdown, and Relative Strength cards;
- Momentum rankings for 5/20/60 sessions;
- Volatility ranking;
- market-relative Sector Rotation state;
- explicit unavailable states for missing benchmark data.

The previous Phase 6 cross-sectional RRG proxy is no longer used for the displayed market-relative rotation. The plot is based on the Phase 7 benchmark-relative output and remains empty/unavailable until verified benchmark data is imported.

## Acceptance and limitations

- Unit/integration tests cover the formulas, exact date alignment, method compatibility, missing benchmark behavior, provenance checks, invalid windows, public read-only access, drawdown peak/trough dates, minimum volatility observations, and breadth coverage.
- CI runs Phase 7 tests, Phase 0–5 regression tests, Phase 6 Node tests, and an embedded JSX parser.
- CI success is controlled-fixture validation, not live official benchmark acceptance, full-dataset validation, or production browser QA.
- Actual official market benchmark history import and a real-data Relative Strength / Sector Rotation validation remain open acceptance gates.

## CI evidence

- Phase 7 GitHub Actions run: https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47529083590
- Branch: `own_index`
- Phase 7 analytics tests: 13 passed.
- Phase 0–5 Python regression suite: 92 passed.
- Phase 6 Node tests: 18 passed, 0 failed.
- Embedded React JSX parser: passed.
- Total tests across the three test commands: 123 passed, 0 failed.
- This is controlled-fixture validation. The separate 47-workbook Phase 1–3 integration workflow is not part of this Phase 7 result.
- Official market benchmark import and methodology certification remain outstanding; the tests validate both the pending/unavailable gate and the calculation path using controlled fixtures.


## Current readiness gate alignment (2026-12-09)

The analytics service now requires the sector series status to be explicitly `verified` before calculating benchmark-relative strength. A legacy `active` record is mapped to `provisional`; it cannot be used as a benchmark-relative input. Provisional and blocked statuses are returned explicitly in ranking/dashboard payloads.

A new regression test verifies that a provisional Total Return series remains unavailable for official Relative Strength even when an official benchmark fixture is present. It does not certify an actual official benchmark; Phase 4 remains `pending_methodology_alignment`. Current Phase 7 CI rerun is pending.
