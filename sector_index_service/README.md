# Sector Index Service — Phase 1 calculation engine

Independent, deterministic calculation service for four separate sector-index series. The service owns only derived index definitions and values. It does not own instrument identity, market prices, issued-share history, or source corporate actions.

## Four independent series

| Internal ID | Weighting | Return basis |
|---|---|---|
| \`sector_cap_price\` | Market capitalization | Price return |
| \`sector_equal_price\` | Equal weight | Price return |
| \`sector_cap_total_return\` | Market capitalization | Total return |
| \`sector_equal_total_return\` | Equal weight | Total return |

All series use one common group base date and base value (default 1000). The two price series and two total-return series are separately calculated and stored under separate IDs.

## Methodology v1.2

- Market-cap price: \(I_t = \sum_i P_{i,t}Q_{i,t}/D_t\). The target level is computed from previous-close market-cap weights and split-adjusted price returns; the new divisor is current aggregate market value divided by that target level. This neutralizes membership and share-count changes without removing market price returns.
- Equal-weight price: arithmetic weighted return using previous-close weights. Weights drift by constituent returns and reset after the close of the first observed session in a new month. Quarterly reset is configurable. Any effective membership change triggers a post-close rebalance; the current session return still uses the previous membership and weights.
- Cap total return: previous-close capitalization weights applied to constituent gross total returns, with weights drifting by total return and resetting on scheduled or membership rebalance dates.
- Equal total return: equal-weight starting weights, natural drift between rebalance dates, and the same membership/rebalance convention as equal-price.
- Cash dividends are per share held immediately before the ex-date event and are reinvested at that session's close. Gross return is the default (tax rate 0); an explicit validated coverage record may supply a tax rate.
- Split and stock-dividend ratios are expressed as new shares per old share. They neutralize split unit changes in price return and are applied to total-return wealth.
- \`share_change\` does not masquerade as a split or dividend. The dated shares input and divisor handle its non-market market-cap change.
- \`valid_to\` on membership is exclusive. A removed constituent still needs a valid observation on the removal date to calculate its final included return.
- Missing active or removal-date prices, invalid prices/shares, duplicate records, overlapping membership, and unverified corporate actions fail closed. No zero-return substitution or forward-fill is performed.
- A suspended member must carry an explicitly marked official carried-forward close with a source reference; a changed price while marked suspended is rejected. Resumption is valued from the last official close, and prior-close weights remain in force for the suspension session.
- Calculation uses Decimal arithmetic at precision 34. SQLite REAL conversion occurs only at the persistence boundary. An SHA-256 fingerprint binds the immutable inputs and algorithm version.

## Total-return data gate

\`calculate_sector_indices\` produces all four series only when a \`CorporateActionCoverage\` record is complete, validated, source-referenced, and spans the entire calculation range. The declared convention is gross cash reinvestment at ex-date close. A coverage object is an explicit upstream attestation; it is not inferred from the presence of corporate-action rows.

The selected repository \`ITMAhDIK/tsetmc-affinity-test-data\` does **not** establish a validated cash-dividend ledger or reinvestment convention. Therefore its real-workbook test exercises the two price indices only and asserts that total-return calculation is rejected. Synthetic tests with explicit validated coverage exercise both total-return algorithms. This is intentional and prevents fabricated TR results.

## Corporate-action support matrix

| Event | Phase 1 behavior |
|---|---|
| Cash dividend | Supported only with verified amount, ex-date and full-range coverage; per pre-event share |
| Stock split | Supported with verified new/old share ratio |
| Stock dividend / bonus shares | Supported with verified new/old share ratio |
| Generic share-count change | Divisor-only; no assumed split or distribution |
| Rights issue | Supported only with verified net rights value per pre-event share plus subscription/reference prices; no zero-value fallback |
| Retained-earnings increase | Normalized to stock dividend only with verified old/new total share counts |
| Cash capital increase | Rights-issue treatment only with complete verified subscription and rights-value fields |
| Special distribution | Unsupported pending explicit event valuation and entitlement policy |
| Unknown or unverified action | Calculation rejected |

The selected test-data labels \`capital_increase\`, \`issued_shares_increase\`, and \`price_adjustment\` are not automatically translated into these normalized action types.

## Architecture and storage

- Pure calculation modules do not access SQLite or call external APIs.
- Market Data remains a read-only upstream source. No Market Data or Sidecar schema is modified.
- The index repository owns only the derived index database and exposes a single-transaction batch write for the four series.
- API routes remain read-only. Jobs are explicit functions and are not scheduled or wired to production.
- Daily refresh currently performs deterministic full-range recomputation because incremental weight/divisor state belongs to a later phase.

## Tests and benchmark

Run:
\`\`\`bash
python -m pytest -q tests/sector_index_service tests/sector_index_phase0
PYTHONPATH=. python tools/benchmark_sector_index_engine.py --output output/sector_index_phase1_benchmark.json
\`\`\`

The real-workbook smoke test uses \`SECTOR_INDEX_TEST_DATA_DIR\` and is run in GitHub Actions against the pinned selected dataset commit. Benchmarks cover 10, 100, 500, 1,000 and 3,000 constituents and record elapsed time and peak traced memory. They are measurements, not hard CI timing gates.

## Explicit non-goals

No production backfill, production scheduling, source-data adapter, frontend change, public API integration, production database write, merge, or deployment is included in Phase 1.


## Phase 2 — historical membership and corporate actions

Phase 2 adds an auditable management layer under `services/` and repositories for effective-dated membership and source-referenced events. `sector_index_constituents` stores the index series, sector code, official `ins_code`, inclusive `valid_from`, exclusive `valid_to`, optional initial weight, adjustment factor, entry provenance/confidence, and exit provenance/confidence. Historical group changes close the old interval and open the new one atomically across all four series. Unknown historical dates are recorded as unresolved issues and are never inferred from the current `instrument_sectors.json` snapshot.

`sector_index_events` stores normalized event fields, source identity, confidence, lifecycle, revisions, and audit entries. The event normalizer accepts only validated/source-confirmed events with required data. Supported events are cash dividends, retained-earnings increases with verified old/new shares, forward/reverse splits, cash capital increases/rights issues with a verified net rights value per pre-event share, and generic issued-share changes for price-index handling only. Mergers and special distributions remain unsupported. Suspension/resumption events are recorded as calculation gates; missing prices are never forward-filled.

Event corrections and cancellation/supersession after application create versioned rebuild requests and mark affected index rows `stale` from the earliest affected date. Rebuilds are not executed automatically. The event application table is idempotent per event and calculation fingerprint.

The selected source contracts do not contain historical sector intervals, a validated cash-dividend ledger, rights valuations, or explicit suspension feeds. Phase 2 therefore provides strict models, repositories, processing interfaces, synthetic tests and quality reporting, but does not fabricate a production historical feed. See `docs/architecture/SECTOR_INDEX_PHASE_2_IMPLEMENTATION.md`.
