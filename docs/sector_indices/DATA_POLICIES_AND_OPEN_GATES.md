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


## Current evidence boundary (2026-12-09)

- The only workbook-based validation scope currently authorized is the exact 47 files in `tests/fixtures/sector_index_phase123_47_manifest.json`; its Phase 0 TSV must match by filename and size.
- The former extra 48th workbook is excluded from current acceptance. Historical 48-file workflow evidence remains historical only.
- The 249-workbook/complete-dataset workflows are manual-dispatch only. They were not run as part of this remediation.
- The existing three-session stale carry policy is implemented but still requires owner/methodology approval and validation against authoritative calendar and suspension states.
- Production universe counts, price/share coverage, dividend completeness, group membership history and actual sidecar identity remain unverified until operator reports are reviewed.
