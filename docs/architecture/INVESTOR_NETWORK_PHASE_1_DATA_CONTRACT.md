# Investor Network — Phase 1 Data Contract and Audit

**Branch:** `fix/backend-stabilization`  
**Scope:** inspect and freeze the input contract; no graph/model algorithm changes.  
**Audit utility:** `tools/audit_investor_network_data.py`

## 1. Authoritative inputs

| Dataset | Owner | Role | Access |
|---|---|---|---|
| Source `shareholder_holdings` | TSETMC collector | Raw dated disclosed-holder observations | Read-only |
| Source `shareholders` | TSETMC collector / identity pipeline | Source identity registry and names | Read-only |
| Source `shareholder_id_xref` | Identity resolver pipeline | Source-to-canonical identity evidence | Read-only |
| Source `company_daily` | TSETMC collector | Same-date issued-share denominator | Read-only |
| Source `companies` | TSETMC collector | Instrument identifiers, CISIN and current share metadata | Read-only |
| Source `trading_days` | TSETMC collector | Daily OHLCV history | Read-only |
| Sidecar `site_holder_history` | Ownership refresh worker | Dated history, change classification, gaps, action/anomaly flags | Read-only |
| Sidecar `site_holder_latest` | Ownership refresh worker | Latest disclosed-holder snapshot | Read-only |
| Sidecar `site_meta` | Ownership refresh worker | Version, refresh marker and source fingerprint | Read-only |
| Dedicated relationship snapshot | Investor Relationship worker | Derived graph/evidence projection | Not an input authority |

The Sidecar is a projection, not a second source of truth. Phase 1 must not write, rebuild, vacuum, migrate or refresh either market database.

## 2. Identity contract

- Primary cross-instrument identity namespace: `share_id`.
- `holder_id` is accepted only where the existing resolver explicitly establishes a stable canonical identity.
- `ondate_share_id` is date-scoped. It remains a separate unresolved key unless a source-backed xref row has a permitted resolver status and a stable canonical target. Never join it by numeric equality.
- `verified_same_source_row` and `inferred_exact_match` are the currently trusted cross-reference statuses. Their different provenance must remain visible; inferred links must not be presented as source-verified.
- `source_id` means the row has its own source identifier; it does not prove cross-company identity.
- `unlinked_record_id` and `ambiguous_not_linked` remain explicit unresolved states. Do not silently drop them from quality reporting.
- Names, normalized names, symbol similarity and company-title similarity are not identity proof.
- Identity keys are composite: `(id_scheme, shareholder_id)`; the same integer in two schemes is not the same investor.

## 3. Observation and event contract

The observation key is `(ins_code, date, id_scheme, shareholder_id)`, with duplicate multiplicity audited rather than silently deduplicated.

Each observation must retain:
- source row key and source database fingerprint;
- instrument code, symbol as observed, and observation date;
- original scheme and shareholder ID;
- shares, reported/calculated ownership percentage and same-date denominator where available;
- identity status and canonical-link provenance;
- data availability, previous observation date, trading-day gap and change-calculation status;
- corporate-action flag/ratio and anomaly flags;
- source price/valuation fields where present.

`not_disclosed`, absent, missing, or unobserved rows are not zero shares and are not sell events. First observations are not purchases. A change across an unobserved interval is not a consecutive-observation event.

## 4. Price, denominator and corporate actions

- Historical close and OHLCV come from `trading_days`; do not substitute today's price for a historical date.
- Issued-share denominator must be positive and date-matched. The current Ownership resolver prefers `company_daily.total_company_shares`, with holdings-row denominator as a fallback in its established contract. If multiple conflicting positive values exist, flag the date; do not select MAX as factual truth.
- Ownership percentage samples in the audit are recalculated only for unique positive same-date `company_daily` denominators. They are illustrative audit calculations, not a replacement resolver.
- Capital increase, split, merger, symbol change and other corporate actions must be separately identified. If no action table is found, the report says unavailable; it must never imply there were zero actions.
- A share-count change around a corporate action is not a buy/sell signal unless normalized against a verified action ratio and the resolver's event contract.

## 5. Instrument aliases and economic families

Use the following evidence tiers:
1. Same CISIN across instrument codes: strong issuer/instrument linkage candidate.
2. Same exact legal company title: review candidate only.
3. Similar symbols, suffixes or numeric variants: heuristic candidate only.

A shared CISIN does not automatically make two listed lines economically interchangeable. Preserve each `ins_code`, symbol, market, dates and instrument class. Family mapping must be effective-dated where source evidence supports it. Do not merge holdings or sum across variants until the economic rights, share class, market and corporate-action lineage are verified.

## 6. Coverage and quality reporting

The audit reports:
- table inventory and columns, including required-table gaps;
- source holdings and history/latest row counts, distinct dates/instruments/IDs and categorical status counts;
- identity xref status/scheme counts, duplicate keys and ambiguous multi-target keys;
- price history coverage, missing close/volume counts and instrument coverage;
- issued-share denominator coverage and missing/non-positive values;
- corporate-action candidate tables and date ranges;
- data-gap/reconciliation/error tables, their available date coverage and category/severity distributions;\n- exact company-title aliases as weaker review candidates than CISIN groups;
- multi-instrument CISIN groups;
- same-date sample calculations: shares / issued shares × 100 and historical close.

The utility is read-only and writes only the optional JSON report file.

## 7. Run on the actual workstation databases

PowerShell from the repository root:

```powershell
python -m py_compile tools/audit_investor_network_data.py tests/investor_relationship_service/test_phase1_data_audit.py
python -m pytest -q tests/investor_relationship_service/test_phase1_data_audit.py
python tools/audit_investor_network_data.py --db "D:\\PATH\\TO\\tsetmc_holdings.sqlite" --sidecar "D:\\PATH\\TO\\site_data.sqlite" --sample-limit 20 --output "investor_network_phase1_audit.json"
```

Use the exact currently active source DB and Sidecar paths. Do not use the stale/incomplete Sidecar identified in earlier project work. Review `sidecar_version`, `last_refresh`, source fingerprint and resolver schema before trusting any row counts.

## 8. Existing 147-workbook research collection — separate evidence source

The separate `ITMAhDIK/tsetmc-affinity-test-data` repository is a research/test collection, not the production source DB or Sidecar. Its documented contract says it contains 147 instrument workbooks plus a classification workbook, and that only `holdings_history` is eligible as holdings observations. Its workbook schema includes `share_id`, `ondate_share_id`, `identity_status`, `data_availability_status`, `shares`, `market_value`, ownership percentages, dates, and reconciliation/metadata sheets.

The previous audit of this collection recorded 1,186 worksheets and 293,533 holdings-history rows, but those figures describe that workbook snapshot only. It is not evidence of current production Sidecar coverage. In that dataset, `not_disclosed_on_date` rows have no shares and must remain absence-of-evidence records.

## 9. Reviewable calculation examples

For a same-date observation with 250 shares and a unique issued-share denominator of 1,000:

`ownership_pct = 250 / 1,000 × 100 = 25.0%`

If the same date has a closing price of 2,500 Rial:

`observed_market_value = 250 × 2,500 = 625,000 Rial`

The second calculation is an observed mark-to-market value, not purchase cost, invested cash, or realized profit. The audit never upgrades it into cost basis.

## 10. Phase 1 exit criteria

Phase 1 is not complete until:
- the audit has been run against the exact active production source DB and Sidecar;
- required tables, Sidecar version, refresh marker and fingerprint are reviewed;
- identity-status counts and duplicate/ambiguous xref samples are reviewed;
- coverage gaps and non-disclosed intervals are quantified;
- corporate-action availability and event-date coverage are confirmed;
- instrument aliases are reviewed and assigned evidence tiers;
- representative same-date denominator and price calculations are reconciled;
- the resulting JSON report is attached to the review record.

No model/graph algorithm tuning, source mutation, Sidecar rebuild, merge or deployment is part of Phase 1.
