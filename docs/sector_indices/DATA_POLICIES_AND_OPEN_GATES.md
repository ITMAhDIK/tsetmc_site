# Sector Index Data Policies and Remaining Source Gates

This document records the calculation behavior used for the designated workbook validation. It does not certify production readiness.

## Price observations and missing sessions

- The calculation calendar is the sorted union of observed group dates in the loaded dataset.
- If an active continuing constituent has no row on one of those dates, the engine carries its previous close and shares forward for at most **three consecutive group sessions**.
- A carried row contributes a zero return for that session and is exposed in point metadata as `stale_constituents`, `stale_count`, and `stale_price_policy`.
- On the next valid observation, the return is measured from the last carried close to the new close.
- A fourth consecutive missing session blocks the calculation. An explicit source row marked stale/suspended remains fail-closed; it is not treated as an ordinary no-trade gap.
- A corporate action on a carried-forward session blocks calculation because its value cannot be reliably determined from a stale close.
- This is a bounded no-trade approximation, not proof that every absent row represents a suspension/no-trade rather than a source-ingestion omission. The source gap remains visible in audit metadata and must be checked before production.

## Staggered history starts

- A single common first date across every instrument is no longer required.
- Each mapped instrument enters the provisional calculation on its first date with both a valid close and an unambiguous as-of issued-share count.
- Entrants do not receive a fabricated return on their entry date.
- This accommodates staggered listing/history coverage, but **does not establish the true historical date of sector membership**. The resulting membership basis remains a current classification snapshot and must not be used to claim survivorship-bias-free historical performance.

## Return-series publication gates

- The designated workbook contract does not establish a complete, independently verified cash-dividend-per-share history.
- Therefore, the full-dataset validation computes and exposes only the two price-return series.
- Total-return series remain blocked and must not be interpreted as if missing dividends were zero.
- Corporate-action rows without independently verified event values remain excluded or fail closed according to the engine contract.

## Unresolved universe coverage

- The pinned dataset contains 249 instrument workbooks.
- The pinned audit found 179 workbook instruments in the current sector reference and 70 without a reference mapping.
- A guarded resolver now queries TSETMC's current instrument metadata for the missing IDs. It accepts a mapping only when the returned `insCode` exactly matches the requested ID and both `cSecVal` and `lSecVal` are present. Unresolved IDs remain excluded; no group is inferred from ticker text or instrument type.
- The resolver's final coverage count and source audit are produced by the full-dataset workflow. These current mappings do not establish historical group membership.
- Groups with no mapped eligible constituents remain unavailable until authoritative group metadata is supplied.

## Production gates still required

1. Reconcile all in-scope instruments across TSE, Fara Bourse, ETFs, commodity, and energy markets.
2. Obtain effective-dated historical `cSecVal` membership.
3. Obtain complete verified cash-dividend-per-share events and a documented reinvestment convention.
4. Validate the three-session stale policy against an authoritative trading calendar and suspension/no-trade feed.
5. Run the live-database Phase 0 audit and verify source provenance, share-count adjustments, delistings, IPOs, and full basket transitions.
6. Run a physical 5x dataset ingestion/load test; the current 5x run expands the engine workload in memory and the full 5x dataset figures are linear projections only.

Until these gates pass, the frontend must label available data as provisional price-return history and must not advertise total-return or historical-membership certification.
