# Sector Index Data Policies and Remaining Source Gates

This document records the calculation behavior used for the designated workbook validation. It does not certify production readiness.

## Price observations and missing sessions

- The calculation calendar is the sorted union of observed group dates in the loaded dataset.
- The existing provisional engine policy carries a continuing constituent's previous close/shares for at most **three consecutive observed group sessions** when the row is absent.
- A carried row contributes a zero return for that session and is exposed in point metadata as `stale_constituents`, `stale_count`, and `stale_price_policy`.
- On the next valid observation, the return is measured from the last carried close to the new close.
- A fourth consecutive missing session blocks the calculation. An explicit source row marked stale/suspended remains fail-closed. This is an implementation policy, not yet an approved production exchange-calendar/suspension rule.
- A corporate action on a carried-forward session blocks calculation because its value cannot be reliably determined from a stale close.
- This is a bounded no-trade approximation, not proof that every absent row represents a suspension/no-trade rather than a source-ingestion omission. The source gap remains visible in audit metadata and must be checked before production.

## Staggered history starts

- A single common first date across every instrument is no longer required.
- Each mapped instrument enters the provisional calculation on its first date with both a valid close and an unambiguous as-of issued-share count.
- Entrants do not receive a fabricated return on their entry date.
- This accommodates staggered listing/history coverage, but **does not establish the true historical date of sector membership**. The resulting membership basis remains a current classification snapshot and must not be used to claim survivorship-bias-free historical performance.

## Return-series publication gates

- The current authorized workbook sample is exactly 47 files, not the former 48-file or 249-file corpus. Workbook fixtures do not establish a complete, independently verified cash-dividend-per-share history.
- Price Return can be calculated provisionally when its price, membership and (for capitalization weighting) observed point-in-time shares meet the relevant gate.
- Total Return is independently gated and remains blocked without complete, verified cash-dividend events and an approved reinvestment convention. Missing dividends are never interpreted as zero.
- Corporate-action rows without independently verified event values remain excluded or fail closed according to the engine contract.

## Unresolved universe coverage

- Historical report only: an earlier 249-workbook corpus audit reported 179 workbook instruments in a then-current sector reference and 70 without a reference mapping. Those figures are not current operational counts and are not accepted as current coverage evidence.
- A guarded resolver exists for current TSETMC instrument metadata and accepts a mapping only when returned `insCode` exactly matches the requested ID and both `cSecVal` and `lSecVal` are present. Its 249-workbook full-corpus validation is now manual-dispatch only and is outside the current authorized task scope.
- The current task is restricted to the exact 47-file manifest. Actual operational universe reconciliation must come from the operator-run production source audit, not historical workbook counts. Current mappings do not establish historical group membership.
- Groups with no mapped eligible constituents remain unavailable until authoritative group metadata is supplied.

## Production gates still required

1. Reconcile all in-scope instruments across TSE, Fara Bourse, ETFs, commodity, and energy markets.
2. Obtain effective-dated historical `cSecVal` membership.
3. Obtain complete verified cash-dividend-per-share events and a documented reinvestment convention.
4. Review/approve the existing three-session stale-price policy against an authoritative trading calendar and suspension/no-trade feed; until then, it remains provisional.
5. Run the live-database Phase 0 audit and verify source provenance, share-count adjustments, delistings, IPOs, and full basket transitions.
6. Run a physical SQLite scale test only from a synthetic dataset derived from the selected 47 workbooks, once authorized within the project; the older 5x in-memory expansion is not a physical database-ingestion benchmark.

Until these gates pass, the frontend must label available data as provisional price-return history and must not advertise total-return or historical-membership certification.


## Official daily-price source versus the exact-47 legacy workbook sample (2026-12-10)

The Provider repository already has an authoritative daily-price collector and persisted `trading_days` source:

- Collector: `collectors/prices.py`
- Endpoint: `ClosingPrice/GetClosingPriceDailyList`
- Canonical raw close: `pClosing`
- Trading-day classification: `DailyPrice.is_trading_day`, which requires a positive trade count when that field exists.
- Excel export: `exporters/excel.py`, which writes a dedicated `prices` worksheet from `repo.get_trading_days(ins_code)`.

The dedicated Provider `prices` worksheet carries `ins_code`, Gregorian/Jalali dates, `p_closing`, trade count/volume/value, `is_trading_day`, `price_basis`, `source_endpoint`, source URL, retrieval timestamp and `data_status`. The documented price basis is `raw_unadjusted_official_close`. A zero-trade stored reference row is labelled `no_trade_reference`, not `observed`.

The owner-authorized 47 workbooks were generated before that daily-price worksheet was part of the workbook export. The successful Phase 0 artifact records exactly the legacy eight-sheet contract for every selected workbook; none of the 47 has a dedicated `prices` sheet. Their `holdings_history.price` values are repeated per-holder observations, not a complete daily exchange-price archive. The Phase 0 structural pass therefore does not establish daily-price completeness.

The Site workbook adapter now prefers the dedicated `prices` sheet when present and accepts only rows with matching instrument identity, matching Gregorian/Jalali date, the exact raw-unadjusted basis and source endpoint, `data_status=observed`, a true traded-day flag and positive `p_closing`. Identical daily duplicates are deduplicated; conflicting same-day closes, adjusted values, invalid dates and `no_trade_reference` rows are excluded. Legacy exact-47 workbooks without the sheet continue through the prior `holdings_history.price` reader with an explicit warning; no price is fabricated and no stale-price limit is extended.

This adapter compatibility change does not add missing observations to the current 47 workbooks. To resolve a genuine coverage blocker, a new source export must be built from the Provider's already-persisted `trading_days` data for the same canonical `ins_code` and date range. This task does not run a collector or modify a production database. The presence of the Provider code path is not proof that the required rows are currently stored for any of the nine instruments.



## Current evidence boundary (2026-12-09)

- The only workbook-based validation scope currently authorized is the exact 47 files in `tests/fixtures/sector_index_phase123_47_manifest.json`; its Phase 0 TSV must match by filename and size.
- The former extra 48th workbook is excluded from current acceptance. Historical 48-file workflow evidence remains historical only.
- The 249-workbook/complete-dataset workflows are manual-dispatch only. They were not run as part of this remediation.
- The existing three-session stale carry policy is implemented but still requires owner/methodology approval and validation against authoritative calendar and suspension states.
- Production universe counts, price/share coverage, dividend completeness, group membership history and actual sidecar identity remain unverified until operator reports are reviewed.
