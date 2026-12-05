# Phase 4 — Validation Against Official Indices

**Branch:** `own_index`  
**Purpose:** validate index-engine behavior with controlled fixtures and compare sector series with official market/industry series only after methodology alignment.

## Validation layers

1. **Engine behavior tests:** controlled fixtures verify weighting, return conventions, corporate actions, suspensions, membership entry, and persistence idempotence.
2. **Official reference comparison:** `sector_index_service.validation.official_benchmark` compares calculated and official daily levels only after all methodology fields match.
3. **Interpretation:** a compatible comparison reports level and daily-return deviations. A non-zero deviation is not automatically an engine failure; tolerance and source methodology must be reviewed separately.

## Required methodology match

Both sides must declare index type (market / industry / sub-industry), weighting method, price-return or total-return convention, base date and value, effective-dated membership basis, total or free-float shares, corporate-action/divisor method, rebalancing frequency, and currency. Missing fields are rejected. Any mismatch returns `incomparable` without numerical metrics. At least two common trading dates are required.

## Official reference sources

- TSETMC exposes selected market indices and industrial/sub-industrial indices. The documented endpoint catalogue lists `Index/GetIndexB1LastAll/All/{market}`, `Index/GetIndexB2History/{index_code}`, and `ClosingPrice/GetIndexCompany/{index_code}` for published indices and constituent membership. See the [TSETMC endpoint reference](https://github.com/BabakEslami/tse-market-data/blob/main/ENDPOINTS.md).
- Fundai documents an index catalogue and daily history endpoint and distinguishes `source=tsetmc` records from Fundai-calculated industry indices. Fundai-calculated indices must not be mislabeled as official TSETMC indices. See [Fundai developer docs](https://fundai.ir/developers).
- Preserve raw responses, retrieval timestamps, exact official index codes, constituent membership snapshots, and methodology evidence for each comparison. Similar names alone are not sufficient.

## Behavioral acceptance tests

- Same percentage move for every member -> equal and capitalization-weighted returns match.
- Small constituent move -> equal-weighted response is greater when its market-cap weight is small.
- Large constituent move -> capitalization-weighted response is greater when its market-cap weight is large.
- Verified capital increase -> no artificial price-index jump.
- Cash dividend -> price-return and total-return series differ by the distribution under the configured reinvestment convention.
- Suspended/stale continuing member -> calculation fails closed; no fabricated flat return is inserted. A production carry-forward policy remains an explicit methodology decision.
- New constituent -> appears on its effective date, earns no pre-entry return, and contributes from the following session.
- Rerun -> same series and no duplicate daily rows.

## Current limitations / gates

- Synthetic behavioral tests validate calculation rules, not completeness of production input histories.
- Phase 3 still lacks certified effective-dated historical group membership and complete verified cash-dividend-per-share history in the designated workbook data. Therefore total-return official comparisons and complete all-history industrial comparisons remain blocked until these source contracts are supplied.
- Each TSETMC benchmark's exact code, constituent universe, base date/value, share basis, dividend convention, corporate-action treatment, and daily history must be archived and reconciled.
- No production index is approved for publication solely because Phase 4 synthetic tests pass.

## Commands

```bash
python -m compileall -q sector_index_service
python -m unittest discover -s tests -p 'test_sector_index_phase4_validation.py' -v
```
