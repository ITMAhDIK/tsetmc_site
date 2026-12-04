# Sector Index Phase 4 — Independent Validation and Benchmarking

## Gate result

Phase 0–3 prerequisite gate: the complete Sector Index Phase 1–3 test directory
has passed in the dedicated CI workflow, and the main Python workflow has also
passed its service integration suites in prior runs.

**Current Phase 4 implementation gate: BLOCKED_PENDING_METHODOLOGY_ALIGNMENT.**
The current runner now collects official TSETMC industry identities, current
index membership, member price/share observations from the 30-day history
endpoint, and published industry-index levels. It independently reconstructs
equal-weight and, where share evidence exists, cap-weighted diagnostic series
and compares them with the official index levels.

These are useful short-window diagnostics, not a certification. Membership is
fixed to the current official snapshot for the comparison window, and the
available 30-day history does not establish historical membership, issued-share/free-float
weights, divisor adjustments, corporate-action treatment or trading-state
semantics across the full published index history. The runner intentionally
exits non-zero while those methodology gates remain open.

The selected workbook sample is not the exchange-wide universe. Its
shareholder valuation prices are not silently relabeled as certified exchange
closes, and its dated share observations are not treated as a complete
historical issued-share ledger.

Phase 4 remains an isolated, read-only validation harness with a narrow
engine-contract extension for explicit suspension provenance. It does not
publish new indices, modify production databases, or expose unverified
benchmark results through public data contracts.

## Independent calculation

`sector_index_service.validation.independent` is intentionally independent
of `sector_index_service.engine`. It includes Decimal reference calculations
for one-period cap-weighted and equal-weighted returns, index row invariant
checks, and normalized benchmark-series comparison metrics.

The official methodology gate is implemented in
`sector_index_service.validation.methodology.assess_methodology_alignment`.
It compares index type, base date/value, price-vs-total-return basis, dividend
policy, member universe, shares/free-float basis, weighting method, divisor
adjustment, corporate-action policy, suspension policy, price basis and trading
calendar. It requires a verified official manifest with a source reference.
Missing fields are reported as `unverified`; differing fields are reported as
`mismatch`. The current TSETMC fetcher does not supply an authoritative
methodology manifest, and the 30-day diagnostic does not establish the
official historical base date/value, so these checks intentionally do not pass.

The independent examples verify:
- 900/100 prior market values with +10%/0% returns => cap-weighted +9%.
- Equal weighting of the same returns => +5%.
- Equal-weighted response to a small constituent move is larger than the
  market-cap-weighted response when the large constituent is unchanged.
- A missing member-price row is not evidence of a suspension. Independent
  benchmark diagnostics use only synchronous dates on which every supplied
  member has an observed close; they do not forward-fill missing prices.
  The production engine now accepts explicit `trading_status` on
  `PriceObservation`. A suspended observation requires a source reference and
  an unchanged official carried-forward close; a changed price while marked
  suspended is rejected. Resumption is calculated from the last official close.
  The Phase 2 management service exposes the verified suspension event and
  explicit price/weight policy to the index adapter. The live TSETMC adapter
  still does not provide a complete historical suspension feed, so official
  historical halt treatment remains a publication blocker.
- Identical constituent returns produce identical cap/equal weighted returns.
- Benchmark comparisons rebase at the first common date and report unmatched
  sessions, daily return MAE/RMSE, correlation, maximum return difference,
  tracking error and maximum cumulative divergence.

## Selected real workbook sample

The dedicated Phase 1–3 selected-workbook smoke-test repository is pinned to
`ITMAhDIK/tsetmc-affinity-test-data@d6ea5a653bdb33725631d3c1e3aa4f3810ec8667`.
These are official TSETMC-published instrument/workbook records curated into a
selected research sample; the sample provenance is official, while its
coverage is not exchange-wide. The separate full-dataset Phase 4 audit uses
the 249-workbook snapshot and revision recorded below.
The current full-dataset validation workflow audits 249 instrument workbooks
from the pinned dataset revision
`679ecac29ecf182da00c64c2400ef84664947ab2`. The latest audit found 1,173
eligible classified instruments, 197 eligible identities matched to the
repository workbooks, 976 eligible identities absent from that repository
sample, and 52 workbooks outside the eligible classification. The sample is
therefore not the exchange-wide universe, even though its source records are
official TSETMC workbooks.

The Phase 1–3 smoke-test job regenerates machine-readable reports from the
older selected sample. Its immutable dataset Git tree is
`f158113e0324ff587152972042927a776ca151a2`, pinned by commit
`d6ea5a653bdb33725631d3c1e3aa4f3810ec8667`. The current Phase 4 full-dataset
workflow separately regenerates its reports from the 249-workbook revision
`679ecac29ecf182da00c64c2400ef84664947ab2`:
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
- The calculation contract now carries explicit trading state and
  suspension provenance. Synthetic tests verify official-close carry-forward,
  preservation of prior-close weights, rejection of price movement during a
  suspension, and resumption from the last official close. The live source
  adapter still lacks a complete historical suspension/resumption feed, so
  production historical halt treatment remains unverified.

Consequently, all sample group price series are marked `incomplete` and total
return series `not_supported`; automated math tests do not upgrade these
statuses.

## Official benchmark comparison

The Phase 4 fetcher now uses the TSETMC CDN routes:

- `Index/GetIndexB1LastAll/All/1` for the official index catalogue.
- `ClosingPrice/GetIndexCompany/{index_code}` for current official members,
  `relatedCompanyThirtyDayHistory` member prices/share observations and
  published `indexHistory`.
- `Instrument/GetInstrumentIdentity/{ins_code}` for
  `sector.cSecVal/lSecVal`; `cgrValCot` remains a market-group code and is
  never treated as an industry code.
- `Index/GetIndexB2History/{index_code}` for the available published
  index-level history.

The fetcher requests official membership and 30-day member observations
for four market benchmarks: TEDPIX, equal-weight total return, weighted price,
and equal-weight price. TEDPIX and the official equal-weight index are treated
as total-return benchmarks; they are not compared with price-only returns while
a complete dividend ledger and reinvestment convention are unavailable.
Price-return diagnostics are compared only with the official price-index
series. For the weighted price index, issued-share and free-float candidates
are reported separately; neither is certified as the official share basis
until a verified methodology manifest is supplied. The equal-weight price
index is compared with equal constituent weights. Results are reported in
`market_benchmark_comparison.csv` and
`benchmark_metrics.json.market_index_comparisons`. Missing inputs are
reported as unavailable rather than replaced with another weighting basis.

The dedicated Phase 4 acceptance suite also re-runs the core market-behavior
regressions: equal returns, small/large constituent impact, capital changes,
cash dividends, suspended-member carry-forward, effective-dated additions and
recalculation idempotency. These synthetic tests validate engine invariants;
they do not replace the independent official-data benchmark gate.

The independent validation runner uses the official membership count as the
group denominator and reports selected-sample coverage against that count.
It also builds a fixed-current-membership 30-day diagnostic price index:
equal-weighted for groups with at least two synchronous member-price dates,
and cap-weighted where dated shares or current share counts are available.
A session is included only when every supplied official member has an
observed close on that date; missing rows are not silently treated as
suspensions or stale closes. The comparison rebases both series to the first
common date and records matched sessions, return correlation, daily-return
MAE/RMSE and cumulative divergence.

The report status is intentionally descriptive:
- `diagnostic_comparison_available`: at least one group has a computable
  independent member-price diagnostic.
- `reference_data_collected_not_compared`: official histories were collected
  but no member-price diagnostic could be calculated.
- `not_compared`: no official reference observations were available.

None of these statuses is a benchmark certification. The implementation gate
remains `blocked_pending_methodology_alignment` until the exchange's historical
membership, official issued-share/free-float weighting rules, divisor adjustments,
corporate-action treatment and trading-state/suspension policy are aligned.
A current-member snapshot held fixed over 30 days cannot be projected across
the full historical index series.

The 30-day member history can provide official closing-price observations and
may include dated `zTitad` values, but it does not establish a complete
effective-dated issued-share or free-float ledger. Total-return indices remain
unsupported until verified dividend entitlements, ex-dates, cash amounts and
reinvestment methodology are available.


## Official methodology evidence

The Iranian market regulation titled «مقررات اجرایی نحوه تغییر در شاخص‌های بورس
و یا تعریف شاخص‌های جدید» (approved ۱۳۸۷/۰۲/۳۰) requires a detailed explanation
of a proposed index's calculation method and mathematical relationships, plus
a trial calculation for at least three months before implementation. This
regulation establishes a documentation and validation expectation; it does not
by itself prove the current TSETMC formula for TEDPIX, the equal-weight index,
or each industry index. The official methodology for each benchmark must still
be obtained and versioned as source evidence before certification:
https://hoghogh.ai/circulars/c-394d88b6

Accordingly, do not infer that a benchmark is price-return or total-return from
its display name, and do not infer free-float or issued-share weighting from
the availability of a current share count. The official methodology manifest
must identify index type, base date/value, dividend treatment, constituent
universe and effective dates, share-count/free-float basis, divisor and
corporate-action adjustments, and suspension/resumption policy. A numerical
comparison is only a certification candidate after these fields and the
calculation window are aligned. In particular, do not compare a price-return
series to TEDPIX or an equal-weight total-return benchmark: use the corresponding
official price-index series for price-only validation, and require a verified
dividend ledger plus reinvestment convention for total-return validation.

## Status and blockers

| Evidence category | Status |
|---|---|
| Independent mathematical reference tests | passed, including synchronous-session/no-forward-fill regressions in the current branch validation workflow |
| Phase 1–3 regression | passed; complete Phase 1–3 suite in CI run 47186809195 |
| Official TSETMC selected-source inventory / data quality | 249 instrument workbooks audited; 197 eligible identities matched; still not the exchange-wide universe |
| Phase 4 implementation validation gate | **BLOCKED_PENDING_METHODOLOGY_ALIGNMENT**; 30-day diagnostics are available but do not certify historical membership, issued-share/free-float basis or divisor treatment |
| Historical price index for all groups | incomplete |
| Total-return index | not supported by current sample |
| Official market benchmarks | price-return candidates are compared only with official price indices; TEDPIX/equal-weight total-return comparisons remain blocked by the dividend ledger and methodology gate |
| Official industry benchmarks | 30-day equal/cap-weight diagnostics are calculated where inputs permit; methodology alignment remains blocked |
| Historical completeness | observed overlap reported; expected-session completeness unavailable |
| Reproducibility evidence | selected workbook snapshot pinned by Git commit and tree SHA; production historical rebuild equivalence not certified |
| Production database changes | none |

Phase 4 is currently blocked pending methodology alignment. The Phase 5 API/runtime implementation and its isolated tests can be assessed independently, but they do not clear this Phase 4 gate. Do not start Phase 6 until the official index methodology, historical membership, free-float weights, divisor treatment and trading-state requirements are validated. This does **not** certify the calculated indices for public/production publication. Full-universe historical coverage and a verified dividend ledger remain separate publication blockers.
