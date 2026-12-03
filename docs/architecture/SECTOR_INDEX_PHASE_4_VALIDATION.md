# Sector Index Phase 4 — Independent Validation and Benchmarking

## Gate result

Phase 0–3 prerequisite gate: PASS on the dedicated Sector Index workflow for commit
`aed8db9fa2d22ebb7c2b0d02f99381c87b7b67a5`. The complete Sector Index
Phase 1–3 test directory passed in the Phase 2/3 CI job. The separate repository
Python workflow's pytest job also passed; its investor-network real-data job
was still running when Phase 4 began.

Phase 4 is implemented as an isolated, read-only validation harness. It does
not change the production index calculation algorithm or public data contracts.

## Independent calculation

`sector_index_service.validation.independent` is intentionally independent
of `sector_index_service.engine`. It includes Decimal reference calculations
for one-period cap-weighted and equal-weighted returns, index row invariant
checks, and normalized benchmark-series comparison metrics.

The independent examples verify:
- 900/100 prior market values with +10%/0% returns => cap-weighted +9%.
- Equal weighting of the same returns => +5%.
- Equal-weighted response to a small constituent move is larger than the
  market-cap-weighted response when the large constituent is unchanged.
- A halted constituent represented by its last official close carried forward
  contributes zero return while retaining its prior weight; the engine's
  current `PriceObservation` contract does not include an explicit
  `trading_state` flag, so halt-state provenance and stale-price detection
  remain a blocker.
- Identical constituent returns produce identical cap/equal weighted returns.
- Benchmark comparisons rebase at the first common date and report unmatched
  sessions, daily return MAE/RMSE, correlation, maximum return difference,
  tracking error and maximum cumulative divergence.

## Selected real workbook sample

The test-data repository is pinned to
`ITMAhDIK/tsetmc-affinity-test-data@d6ea5a653bdb33725631d3c1e3aa4f3810ec8667`. These are official TSETMC-published instrument/workbook records curated into a selected research sample; the sample provenance is official, while its coverage is not exchange-wide.
The Phase 0 audit inventory describes 147 instrument workbooks plus one
classification workbook (148 XLSX files total). This is a selected research
sample, not the exchange-wide universe.

The Phase 4 job regenerates machine-readable reports from the selected sample. The immutable dataset Git tree is `f158113e0324ff587152972042927a776ca151a2`, pinned by commit `d6ea5a653bdb33725631d3c1e3aa4f3810ec8667`:
`group_coverage.csv`, `universe_reconciliation.csv`, `data_quality.csv`,
`corporate_action_validation.csv`, `historical_continuity.csv`,
`benchmark_comparison.csv`, `anomaly_register.csv`,
`benchmark_metrics.json`, `reproducibility_report.json`, and
`validation_summary.md`.

Important limitations are retained:
- The dataset is official TSETMC-published source data. However, the
  `holdings_history.price` field is the price recorded in the shareholder
  valuation history; this field alone is not an official index-level series
  and must not be silently relabeled as a certified daily close for benchmark
  replication.
- Dated `total_company_shares` observations are not a complete daily issued
  shares ledger.
- Current classification does not establish historical group membership.
- Corporate-action rows are not normalized verified financial events.
- The sample does not establish complete dividend-per-share coverage.
- No complete expected trading calendar is supplied, so calendar-session
  completeness is not inferred from date gaps.
- The production `PriceObservation` contract has no explicit trading-state
  field. A carried-forward close scenario is numerically tested, but halt
  provenance and stale-price exposure are not certifiable.

Consequently, all sample group price series are marked `incomplete` and total
return series `not_supported`; automated math tests do not upgrade these
statuses.

## Official benchmark comparison

The benchmark comparison engine is implemented and accepts two date-to-level
series, but the CI job does not fabricate reference observations or use the
engine's own output as a reference. No official benchmark CSV was provided to
the isolated run, so `benchmark_metrics.json` correctly reports
`not_compared`.

Potential retrieval routes are documented in the report:
- TSETMC's Members Chart API exposes index history through
  `https://members.tsetmc.com/tsev2/chart/data/IndexFinancial.aspx?i={index_code}&t=ph`;
  the index identifier and returned schema still need to be captured.
- Do not rely on the CDN `IndexB1LastAll` endpoint without checking it live:
  current community endpoint documentation marks it deprecated/empty and
  reports that TSETMC CDN endpoints are geo-blocked outside Iran.
- Fundai's developer catalogue documents exchange-published series with
  `source=tsetmc`, including `tedpix`, `equal_weight`, `ifx`, and TSETMC
  industry identifiers. Historical calls require an API key and may consume
  credits. Fundai's own `industry-<slug>` series are provider-calculated and
  must not be mislabeled as official TSETMC industry indices. No paid request
  or external API key was used in this phase.

Before a numerical comparison is accepted, the benchmark's index type, base
date/value, return convention, constituent universe, historical membership,
share counts, free-float, divisor, corporate actions and trading calendar must
be aligned. The metrics are descriptive only until this gate passes.

Reference documentation: https://fundai.ir/developers (index catalogue and
history sections); the TSETMC Members Chart API route is recorded above.
Dedicated Phase 0–4 workflow: https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47186809195.

## Status and blockers

| Evidence category | Status |
|---|---|
| Independent mathematical reference tests | passed; 9 tests in dedicated CI run 47186809195 |
| Phase 1–3 regression | passed; complete Phase 1–3 suite in CI run 47186809195 |
| Official TSETMC selected-source inventory / data quality | passed; pinned 147-instrument-workbook sample audited; not the exchange-wide universe |
| Phase 4 implementation validation gate | **PASS WITH LIMITATIONS**; independent math and selected real-data audit/integration evidence are accepted for proceeding to Phase 5 |
| Historical price index for all groups | incomplete |
| Total-return index | not supported by current sample |
| Official market and equal-weight benchmark | not compared; official observations and aligned universe are still required |
| Official industry benchmarks | catalogue discovery and methodology alignment required per index |
| Historical completeness | observed overlap reported; expected-session completeness unavailable |
| Reproducibility evidence | selected workbook snapshot pinned by Git commit and tree SHA; production historical rebuild equivalence not certified |
| Production database changes | none |

Phase 4 implementation validation is accepted with limitations so Phase 5 API/runtime work can proceed. This does **not** certify the calculated indices for public/production publication. Official index-level benchmark comparison, full-universe historical coverage, effective-dated membership, verified dividend ledger and suspension-state provenance remain separate publication blockers. Phase 5 may proceed without claiming those gates have passed.
