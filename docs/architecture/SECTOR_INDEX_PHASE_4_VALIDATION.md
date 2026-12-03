# Sector Index Phase 4 — Independent Validation and Benchmarking

## Gate result

Phase 0–3 prerequisite gate: the complete Sector Index Phase 1–3 test directory
has passed in the dedicated CI workflow, and the main Python workflow has also
passed its service integration suites in prior runs.

**Current Phase 4 implementation gate: BLOCKED_PENDING_OFFICIAL_COMPARISON.**
The current runner collects official TSETMC industry identities and index-level
history observations, but it does not yet compare a calculated sector series
against a methodologically aligned official series. The runner intentionally
exits non-zero while that comparison gate remains open.

The pinned 147-workbook sample is not the exchange-wide universe and does not
provide complete effective-dated membership, certified daily close/share
history, or an aligned official divisor methodology. Those gaps cannot be
resolved by relabeling shareholder valuation prices or by treating reference
history collection as a successful comparison.

Phase 4 remains an isolated, read-only validation harness. It does not change
the production index calculation algorithm or public data contracts.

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
series. The current CI fetcher now retrieves TSETMC's official index catalogue,
industry identities (`cSecVal/lSecVal`), and available official market and
industry index histories. When these references are retrieved, the report uses
`reference_data_collected_not_compared`; if retrieval is unavailable, it uses
`not_compared`.

Neither status means that the calculated sector series passed a benchmark
comparison. The 147-workbook sample is not the exchange-wide universe and
does not provide complete effective-dated membership, certified daily close
and issued-share history, or aligned official divisor/free-float methodology.
The independent validation runner therefore keeps
`phase4_implementation_gate=blocked_pending_official_comparison` and exits
non-zero until a valid comparison is actually performed.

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
| Official TSETMC selected-source inventory / data quality | selected 147-instrument-workbook sample audited; not the exchange-wide universe |
| Phase 4 implementation validation gate | **BLOCKED_PENDING_OFFICIAL_COMPARISON**; reference data collection does not satisfy the calculated-series comparison gate |
| Historical price index for all groups | incomplete |
| Total-return index | not supported by current sample |
| Official market and equal-weight benchmark | reference histories can be collected; calculated series are not compared |
| Official industry benchmarks | official catalogue/history discovery implemented; calculated-series comparison and methodology alignment still required |
| Historical completeness | observed overlap reported; expected-session completeness unavailable |
| Reproducibility evidence | selected workbook snapshot pinned by Git commit and tree SHA; production historical rebuild equivalence not certified |
| Production database changes | none |

Phase 4 is currently blocked pending a valid official benchmark comparison. The Phase 5 API/runtime implementation and its isolated tests can be assessed independently, but they do not clear this Phase 4 gate. Do not start Phase 6 until the official comparison and the remaining critical Phase 4 validation requirements are resolved. This does **not** certify the calculated indices for public/production publication. Full-universe historical coverage, effective-dated membership, verified dividend ledger and suspension-state provenance remain separate publication blockers.
