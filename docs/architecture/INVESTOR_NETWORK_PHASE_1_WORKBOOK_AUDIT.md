# Phase 1 — Existing 147-instrument workbook audit

**Audit source:** `ITMAhDIK/tsetmc-affinity-test-data`  
**Audited branch snapshot:** `main` at commit `d6ea5a653bdb33725631d3c1e3aa4f3810ec8667`  
**Audit workflow:** [Investor affinity validation run 32](https://github.com/ITMAhDIK/tsetmc-affinity-test-data/actions/runs/47079361035)  
**Artifact:** `investor-affinity-dataset-audit`  
**Scope warning:** This is the separate 147-instrument research workbook collection. It is not the active production holdings SQLite or Sidecar.

## Collection inventory

| Metric | Audited value |
|---|---:|
| Excel files total | 148 |
| Instrument workbooks | 147 |
| Classification workbook | 1 |
| Worksheets | 1,186 |
| Total workbook bytes | 74,936,415 |
| Holdings-history observations | 293,533 |
| Distinct instruments | 147 |
| Distinct composite investor keys | 65,963 |
| Workbooks with read errors | 0 |
| Duplicate natural observation keys | 0 |

## Worksheet rows

| Worksheet | Non-empty rows |
|---|---:|
| `holdings_history` | 293,533 |
| `company_history` | 78,593 |
| `shareholders` | 70,768 |
| `corporate_actions` | 181 |
| `data_gaps` | 107,936 |
| `reconciliation` | 270,690 |
| `errors` | 24,414 |
| `metadata` | 15,582 |

The classification workbook has separate market/universe sheets and must not be ingested as investor holdings.

## Identity and availability

| Field | Count |
|---|---:|
| `share_id` keys | 578 |
| `ondate_share_id` keys | 65,385 |
| `share_id` observation rows | 153,706 |
| `ondate_share_id` observation rows | 139,827 |
| `inferred_exact_match` observation rows | 136,795 |
| `source_id` observation rows | 16,911 |
| `unlinked_record_id` observation rows | 139,753 |
| `ambiguous_not_linked` observation rows | 74 |
| `observed` rows | 223,688 (76.21%) |
| `not_disclosed_on_date` rows | 69,845 (23.79%) |

The 65,385 date-scoped `ondate_share_id` identities are not a population of known distinct real-world investors. They are source keys without cross-instrument identity proof. They must not be joined to each other or to `share_id` by numeric equality.

The 69,845 `not_disclosed_on_date` rows have no shares. They represent unavailable/disclosed-list absence, not zero ownership and not proof of sale.

## Data completeness and valuation

| Missing field in holdings history | Count | Share of rows |
|---|---:|---:|
| Shares | 69,845 | 23.79% |
| Market value | 110,372 | 37.60% |
| Reported ownership percentage | 69,845 | 23.79% |
| Calculated ownership percentage | 103,840 | 35.38% |
| Gregorian date companion | 0 | 0.00% |

All 293,533 rows have an investor ID, date, ID scheme and Gregorian companion date according to the workbook audit. There were no non-positive or unparseable shares among populated share values.

Valuation status counts:
- `ok`: 98,810
- `reference_price_no_trade_on_date`: 84,351
- `no_price_record_for_date`: 40,527
- `shares_unavailable`: 69,845

A reference price on a non-trading observation date is not the same thing as an actual same-day execution price.

## Change and reconciliation signals

Change-type counts:
- `unchanged`: 130,259
- `new`: 70,799
- `increase`: 14,668
- `decrease`: 7,962
- `unknown`: 69,845

Entry-status counts:
- `first_observed_unconfirmed`: 70,768
- `reappeared_after_not_disclosed`: 31
- missing entry status: 222,734

Reconciliation categories:
- `identity_link`: 177,711
- `missing_observation`: 74,003
- `reported_vs_calculated`: 11,724
- `total_shares`: 3,289
- `disclosed_sum`: 3,894
- `corporate_action_adjustment`: 29
- `possible_duplicate_identity`: 40

Reconciliation severity:
- `info`: 251,902
- `warning`: 15,039
- `error`: 3,749

The 181 corporate-action worksheet rows and 29 reconciliation rows categorized as `corporate_action_adjustment` demonstrate that corporate-action context exists in this research collection. They do not prove that the production source DB has an equivalent normalized table or that every event has a verified ratio/effective date.

## Reviewable calculation example (illustrative arithmetic)

For a valid observed row with 250 shares and a unique same-date issued-share denominator of 1,000:

`250 / 1,000 × 100 = 25.0% ownership`

If a valid historical close for that instrument/date is 2,500 Rial:

`250 × 2,500 = 625,000 Rial observed market value`

The latter is not invested capital or purchase cost. It is a dated mark-to-market amount only. The numbers in this arithmetic example are a transparent fixture/example, not claimed to be a sampled workbook row.

## Phase 1 implications

1. Stable `share_id` coverage is small (578 keys) relative to date-scoped IDs. The network cannot be built by assuming every visible numeric ID is globally stable.
2. Identity evidence, source observations and derived features must remain separate. `inferred_exact_match` must not be relabeled as source-verified.
3. Not-disclosed rows are a major coverage condition (23.79%), not missing values to fill with zero.
4. Historical price availability and valuation status must be modeled explicitly; current prices must never be backfilled into historical valuation.
5. Corporate actions and missing-observation intervals are present and need to remain visible in the event contract.
6. This research workbook audit cannot replace the production source/Sidecar audit. The Phase 1 exit gate still requires running `tools/audit_investor_network_data.py` against the exact active DB paths and reviewing its JSON output.
