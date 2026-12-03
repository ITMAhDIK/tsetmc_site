# Investor Network — Phase 2 Feature Store

**Status:** Implemented on branch fix/backend-stabilization; no production activation.  
**Feature set:** investor_profile version 1.0.0  
**Storage:** dedicated append-only SQLite database owned by Investor Feature Store.

## 1. Purpose and boundaries

Phase 2 creates a reusable investor-date feature layer. It does not modify the source holdings database, Ownership Sidecar, Portfolio database, Ownership service, or Investor Relationship graph database. It does not train a model, assign capital tiers, infer purchase cost, or publish a public API.

The input adapters open source and Sidecar with SQLite mode=ro, attach them read-only, and set PRAGMA query_only=ON. The only writable database is the dedicated Feature Store selected with --output.

## 2. Identity contract

- Raw share_id is the primary stable namespace and is retained as share_id:<id>.
- holder_id is accepted only when exactly one xref row maps it to a stable share_id or holder_id target with status verified_same_source_row or inferred_exact_match.
- ondate_share_id is accepted only through the same unique, trusted xref rule. It is never linked by numeric equality.
- inferred_exact_match has an explicit 0.85 identity-confidence weight; verified_same_source_row and direct share_id have 1.0.
- Unsupported, unresolved, duplicate-xref and ambiguous identities remain in source_observation_audit and are excluded from investor aggregation.
- If two source identities resolve to the same investor, instrument and date, both positions are excluded for that key. The builder never adds them together.

## 3. Observation and valuation semantics

A position exists only for a source shareholder_holdings row with a valid date, positive shares and an accepted investor identity.

    market_value = shares × trading_days.p_closing

The price must be positive and unique for the exact same ins_code and date. Missing, nonpositive or conflicting same-date prices result in a NULL market value and a visible price_status; a different date's price is never substituted.

visible_assets_value is the sum of positions with valid same-date prices. It is explicitly a priced observed value, and may be partial. value_coverage_ratio reports the share of observed positions with valid prices. It is not cost basis, cash invested, total wealth, or a full portfolio valuation.

No rows are generated for dates on which the investor has no eligible source observations. Holdings are never carried forward, interpolated, or forward-filled.

## 4. Feature definitions v1.0.0

| Feature | Definition |
|---|---|
| visible_assets_value | Sum of valid same-date priced positions; NULL if no position can be priced |
| position_count | Eligible positions on the exact date |
| company_count | Distinct ins_code values on the exact date; issuer variants are not merged |
| sector_count | Distinct official cSecVal values; NULL if none are known |
| mean_position_value | Arithmetic mean of valid position market values |
| median_position_value | Median of valid position market values |
| observed_dates_count | Number of distinct dates with eligible observed positions up to this snapshot |
| first_observed_date / last_observed_date | First eligible observation date and this snapshot date |
| observation_span_calendar_days | Calendar-day distance between first observation and snapshot; not uninterrupted ownership |
| positions_increased_count / positions_decreased_count | Count of position-level deltas that pass the Sidecar consecutive-observation and quality gates |
| shares_change_observation_count | Number of positions with a usable shares delta; the raw delta remains at position level |
| identity_confidence_mean / identity_confidence_min | Mean and minimum accepted identity evidence weight across positions |
| value_coverage_ratio | Priced positions / eligible positions |
| sector_coverage_ratio | Positions with known official sector / eligible positions |
| shares_change_coverage_ratio | Positions with eligible change / eligible positions |

Share-count deltas are not summed across different issuers because share units are not economically comparable across instruments. The actual shares_change is retained for each instrument-position row.

## 5. Change and corporate-action controls

The builder uses site_holder_history.shares_change only when:
- there is exactly one Sidecar row for the source observation key;
- data_available=1;
- change_calculation_status=consecutive_observations;
- change_type is increase or decrease;
- no corporate action, non-unit action ratio or anomaly flag is present;
- the delta is non-null and directionally consistent.

First observations, missing-observation spans, unknown/unchanged changes, corporate actions, anomalies, missing Sidecar matches and inconsistent deltas are retained with a reason code but do not enter change features.

## 6. Feature Store persistence and reproducibility

The dedicated database contains:
- feature_set_registry: immutable feature definition and SHA-256 hash;
- feature_runs: run ID, version, timestamps, as-of cutoff, source fingerprint, Sidecar refresh marker/version, code version, status and metrics;
- feature_snapshots: one investor-date feature vector per completed run;
- position_observations: raw position values, exact-date price, value, sector and change-quality provenance;
- source_observation_audit: source identity, source row, disposition and exclusion reason.

Runs are append-only. A new run never overwrites a previous run. A definition cannot change under the same feature-set version; increment the version when a formula or semantic definition changes. Failed runs are marked failed and are not valid feature snapshots for downstream models.

## 7. Execution

From repository root (PowerShell):

~~~powershell
python -m py_compile investor_feature_store/builder.py investor_feature_store/worker.py tests/investor_feature_store/test_builder.py
python -m pytest -q tests/investor_feature_store tests/investor_relationship_service
python -m investor_feature_store.worker --source "D:\PATH\TO\tsetmc_holdings.sqlite" --sidecar "D:\PATH\TO\site_data.sqlite" --output "D:\PATH\TO\investor_features.sqlite" --sectors "data\instrument_sectors.json" --code-version "phase2-1.0.0"
~~~

Use the exact active source and Sidecar paths verified in Phase 1. The output must be a dedicated Feature Store path, never either input database.

## 8. Known limitations and non-claims

- company_count is an instrument-code count, not a verified legal-issuer count. CISIN/title aliases are not merged.
- Sector coverage depends on the reviewed instrument_sectors.json registry. Unknown sector is NULL/coverage gap, not a fabricated category.
- Visible value is partial mark-to-market value of disclosed positions, not cost basis or total assets.
- observed_dates_count counts dates with eligible observations; observation_span_calendar_days does not claim continuous ownership between them.
- No production source/Sidecar audit or production Feature Store build is performed by CI. CI uses disposable synthetic databases.
- No model training, capital classification, affinity scoring changes, API exposure, merge, deployment or production activation is part of Phase 2.
