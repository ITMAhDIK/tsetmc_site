# Phase 1 — Sector Index Calculation Engine

**Branch:** `own_index`  
**Scope:** Independent calculation engine, domain models, SQLite repositories, and orchestration jobs.  
**Data boundary:** Tests use controlled synthetic fixtures and the previously selected workbook sample only where a schema contract is relevant. No final production database or complete final dataset run is part of this phase.

## Four independent series

- `sector_cap_price`: capitalization-weighted price return.
- `sector_equal_price`: equal-weighted price return.
- `sector_cap_total_return`: capitalization-weighted total return.
- `sector_equal_total_return`: equal-weighted total return.

All series default to a base value of 1000. The API builds four distinct definitions and series; a price series is never relabelled as total return.

## Calculation contracts

- Capitalization is `close × shares`; the share basis is explicit on `IndexDefinition` (`total_shares` by default, `free_float` reserved as a distinct declared convention).
- Capitalization weights use prior-session eligible market capitalization.
- Equal weights are reset on the configured monthly (default) or quarterly schedule and drift with relative constituent returns between rebalances.
- Cash dividends enter only total-return calculations. Price-return and total-return outputs remain separate.
- Stock splits/bonus share multipliers normalize the prior close for comparable price returns. Corporate actions are rejected unless verified by default.
- Active constituents are effective-dated. Missing observations, stale prices, duplicate symbol/date rows, and complete constituent turnover fail closed rather than silently dropping data.
- A new constituent starts contributing from its first observed close; its first return is measured from the next session. Effective membership changes trigger a one-off equal-weight reset so the next session reflects the new member set; scheduled monthly/quarterly resets remain in force.
- Divisor helpers expose continuity math. Full transition policy for IPOs, removals, rights issues, and other exceptional events remains an explicit follow-on refinement and is not inferred from unverified labels.

## Components

- `engine/`: pure market-cap, weighting, return, corporate-action, divisor, membership, and index calculation logic.
- `models/`: immutable definitions, points, constituents, and action events.
- `repositories/`: SQLite persistence for index definitions/points and effective-dated constituent history.
- `jobs/`: deterministic historical backfill and daily calculation orchestration. Market-data acquisition is injected and remains outside this service.
- `api.py`: stable Python entry points and serialization.

## Validation

Run:

```bash
python -m compileall -q sector_index_service
python -m unittest tests.test_sector_index_engine -v
```

The 14 tests cover all four series, base value, cap/equal weighting, weight drift, membership transitions, dividend treatment, split/share-count normalization, rejection of unverified actions, stale/missing data, divisor continuity, and SQLite round trips. No production dataset was loaded by these tests.

## Known limitations before production use

1. The divisor transition model still needs explicit, separately tested rules for IPO inclusion, removals, rights issues, and full constituent turnover.
2. Suspension carry-forward limits and stale-price expiry policy are not yet configurable.
3. Historical group changes and share-count provenance must be supplied by upstream repositories; this service does not infer them.
4. Free-float weighting is represented as a distinct definition field but requires validated historical float inputs before activation.
5. The initial calculator is a deterministic engine foundation, not a production-ready historical index publication pipeline.
