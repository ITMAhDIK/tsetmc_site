# Investor Network — Phase 4 Co-Investment Overlap Graph

**Status:** Implemented on fix/backend-stabilization; synthetic tests and CI only; no production graph build or activation.  
**Graph:** co_investment_overlap version 1.0.0.  
**Score meaning:** strength of observed co-investment evidence, not a probability or a social-relationship claim.

## 1. Purpose and separation from the event-affinity graph

Phase 4 adds a graph based on **same-date disclosed co-ownership**. It is intentionally separate from the pre-existing event/co-movement graph:

- The existing Investor Relationship graph scores temporally adjacent disclosed ownership-change episodes.
- The Phase 4 graph scores investors who are observed holding the same eligible economic company on the same dates, across multiple companies and dates.

These evidence types are not summed into one opaque score. They have separate projections, endpoints, and score semantics. Phase 4 does not modify the existing event engine or its stored graph.

The graph is an observational network of disclosed positions. It does not prove that the investors know each other, coordinate, trade together, or have a beneficial-ownership relationship.

## 2. Instrument scope

Only equity_universe rows satisfying all three conditions are eligible:

- market IN ('TSE', 'IFB', 'IFB_BASE');
- kind = 'ordinary_equity';
- decision = 'eligible'.

Options, futures, funds, debt securities, commodity instruments, subscription rights, and unclassified/review instruments are excluded. The query uses the source equity_universe on a read-only connection; the Feature Store alone does not determine instrument eligibility.

## 3. Identity and name policy

The input is one selected, completed Phase 2 Feature Store run (investor_profile 1.0.0). Each position must carry a stable canonical key in one of these namespaces:

- share_id;
- holder_id, only where Phase 2 has resolved it through a unique trusted cross-reference.

Phase 2's accepted statuses and confidence values are preserved. Unresolved ondate_share_id, name-only identities, malformed IDs, non-positive shares, and untrusted identity states do not participate. Names are display metadata only; they never create, merge, or strengthen an investor identity.

Multiple source lines that resolve to the same manually verified economic-company family are collapsed into one company witness for that investor/date. They are not independent co-investment evidence.

## 4. Exact co-observation rules

A co-investment witness exists only when two distinct canonical investors both have positive disclosed positions for the same economic-company key on the **exact same Gregorian observation date**.

- shared_company_date_count counts distinct (economic company, observation date) witnesses.
- shared_observation_dates counts unique calendar dates on which at least one same-company co-holding witness exists.
- overlap_start_date and overlap_end_date are the first and last observed co-holding dates.
- overlap_calendar_span_days is the elapsed calendar span between those dates, **not continuous ownership**.
- shared_date_coverage_ratio is shared dates divided by the smaller of the two investors' observed-date counts. It describes co-presence among dates on which each investor has some eligible disclosed observation. It is not a completeness-adjusted absence measure.

The engine never forward-fills holdings. An investor missing from a disclosed list is not treated as having zero shares, selling, or exiting.

The default edge gate requires at least **two distinct common economic companies and two distinct shared observation dates**. Both settings are configurable and are stored in the graph metadata.

## 5. Instrument families and duplicate evidence

The only supported family source is the manually reviewed docs/data/instrument_families.json registry. A group is active only with status equal to verified_equivalent_share_line.

Each group contains at least two ins_codes and may have effective_from / effective_to dates. Overlapping memberships of one instrument in different verified families fail closed.

The registry is deliberately empty initially. Do not populate it using symbol suffixes, company-title similarity, legal-name repetition, or CISIN equality alone. A common CISIN can be a review candidate but does not prove that listed lines have interchangeable economic rights. Until an equivalent-share-line family is verified, each ins_code remains its own economic-company key.

A read-only candidate report can be generated from the source database:

~~~powershell
python tools/audit_instrument_family_candidates.py --db "D:\PATH\TO\tsetmc_holdings.sqlite" --output "instrument_family_candidates.json"
~~~

The report groups eligible ordinary-equity lines by exact CISIN as **not-approved review candidates**. It never writes to the approved family registry and never auto-collapses a candidate. Review the share class, rights, market/listing line, effective dates and corporate-action lineage before manually approving an entry in docs/data/instrument_families.json.

## 6. Frequent companies and chance adjustment

A company repeatedly appearing in many investor portfolios must not create the same evidence weight as a rare co-holding.

For a graph window:

- N is the number of canonical investors with at least one eligible disclosed position.
- df(c) is the number of distinct canonical investors observed in economic company c.
- The normalized inverse-frequency weight is:

rarity(c) = ln((N + 1) / (df(c) + 1)) / ln(N + 1)

The weight is clamped to [0, 1]; an almost ubiquitous company therefore receives very little weight.

The graph also estimates an independent random-overlap baseline:

- dA / dB are the distinct observed economic-company counts for investors A and B.
- M is the number of distinct economic companies actually observed in the selected Phase 2 feature window, after verified family collapsing.
- expected_common_company_count = dA × dB / M.

This deliberately uses observed coverage, not the full eligible exchange universe. Using all eligible symbols when history is available for only a small subset would make the expected overlap artificially small and inflate chance-lift. The selected window's observed company count is included in graph metrics.
- chance_lift = (observed_common_company_count + 0.5) / (expected_common_company_count + 0.5).
- chance_adjustment_strength = min(1, max(0, ln(chance_lift) / ln(10))).

The baseline is a transparent portfolio-set null approximation over observed coverage, not a statistical p-value. It does not correct for every market-selection or disclosure bias.

## 7. Score and confidence

The score is deterministic, bounded to [0, 100], and interpreted only as **co-investment evidence strength**.

First calculate:

- weighted_company_jaccard: sum of rarity weights for common economic companies divided by the sum of rarity weights for the pair's union of observed economic companies;
- company_rarity_weight: mean rarity weight across the pair's common companies;
- persistence: 0.65 × (1 − exp(−shared_observation_dates / 4)) + 0.35 × min(1, overlap_calendar_span_days / 60);
- sector_jaccard: Jaccard similarity of known official cSecVal sector codes across the investors' observed companies;
- identity_confidence: mean accepted Phase 2 identity confidence across the pair's exact shared-company/date witnesses.

Then:

score = 100 × identity_confidence × (0.50 × weighted_company_jaccard × company_rarity_weight + 0.30 × persistence + 0.15 × chance_adjustment_strength + 0.05 × sector_jaccard)

evidence_confidence = identity_confidence × (1 − exp(−common_company_count / 2)) × (1 − exp(−shared_observation_dates / 3))

Neither score is calibrated as a probability. A score of 80 does **not** mean an 80% chance of friendship, coordination, or common trading intent. Sector similarity is deliberately secondary and cannot create an edge without same-date co-investment evidence.

## 8. Corporate actions and anomalies

The Phase 4 builder reads the source corporate_actions table read-only when its schema contains a supported instrument and effective-date column. Recorded observations within the configured guard window (default ±1 calendar day) are excluded. Cancelled, rejected, void, and deleted action rows are ignored.

The builder also excludes Phase 2 position rows whose shares_change_status explicitly marks a corporate action or source anomaly. Other missing change classifications do not invalidate a positive observed position; the Phase 4 signal is co-presence, not a buy/sell event.

If the source corporate-action table exists but lacks a usable schema, its status is recorded as unavailable rather than described as having no actions. A missing corporate-action table is likewise explicit in graph metadata.

## 9. Candidate-generation safety and coverage

Candidate pairs are generated from economic-company postings with no more than max_investors_per_company distinct investors (default 1,500). Very high-prevalence companies are not allowed to seed quadratic pair expansion, but they remain part of the portfolio sets and can contribute evidence to a pair discovered through another company. Their skipped counts and skipped pair opportunities are recorded.

The total candidate-pair safety limit defaults to 1,000,000. Exceeding it raises an error and **does not publish a truncated graph**. Narrow the date window or deliberately raise the explicit limit after reviewing capacity. A graph with many skipped high-prevalence companies must be interpreted with that coverage limitation.

## 10. Phase 3 capital-tier connection

An optional completed Phase 3 classification database/run can be joined to graph nodes. The selected tier, model version, reference value and unknown reason are attached as node metadata.

Capital tier does **not** affect candidate generation, edge score, confidence, or evidence weights. The join can be omitted; all nodes then receive unknown capital-tier metadata. A missing classification is not inferred from position size inside Phase 4.

## 11. Persistence, ownership and APIs

The builder reads the Phase 2 Feature Store and source equity_universe / corporate-action inputs in SQLite mode=ro with PRAGMA query_only=ON. It writes only a dedicated investor_co_investment.sqlite projection through a temporary file, validates PRAGMA integrity_check, then atomically replaces that derived projection.

Tables:

- metadata: selected source/feature/model versions, scope, window, thresholds, score semantics and coverage diagnostics;
- investor_nodes: canonical identity, observed portfolio coverage, sector evidence and optional Phase 3 tier;
- co_investment_edges: pair metrics, score, confidence, chance adjustment and overlap history;
- co_investment_evidence: per-economic-company shared dates, instrument codes, sectors, prevalence, rarity weight, and a per-date evidence ledger containing each side's identity status/confidence plus original source scheme, source shareholder ID and source row ID where available.

The evidence ledger is built from the Phase 2 position observations. It preserves raw observation references without using names to establish identity.

Read-only API endpoints:

- GET /api/v1/investor-overlap/summary
- GET /api/v1/investor-overlap/search?q=...
- GET /api/v1/investor-overlap/{id_scheme}/{shareholder_id}

The graph output path is INVESTOR_OVERLAP_DB_PATH, defaulting to /var/lib/tloomberg/relationships/investor_co_investment.sqlite. Caddy routes these endpoints through the existing Investor Relationship API service.

## 12. Build and validation

From the repository root in PowerShell, after a valid Phase 2 Feature Store exists:

~~~powershell
python -m py_compile investor_relationship_service/overlap_engine.py investor_relationship_service/overlap_repository.py investor_relationship_service/overlap_worker.py
python -m pytest -q tests/investor_relationship_service/test_overlap_engine.py tests/investor_relationship_service/test_overlap_repository.py tests/investor_relationship_service/test_overlap_api.py

python -m investor_relationship_service.overlap_worker --features "D:\PATH\TO\investor_features.sqlite" --source "D:\PATH\TO\tsetmc_holdings.sqlite" --output "D:\PATH\TO\investor_co_investment.sqlite" --site-dir "." --family-registry "docs\data\instrument_families.json" --window-days 365 --min-common-companies 2 --min-shared-dates 2
~~~

Optional Phase 3 join:

~~~powershell
python -m investor_relationship_service.overlap_worker --features "D:\PATH\TO\investor_features.sqlite" --source "D:\PATH\TO\tsetmc_holdings.sqlite" --output "D:\PATH\TO\investor_co_investment.sqlite" --classification-store "D:\PATH\TO\investor_capital_classification.sqlite" --classification-run-id "COMPLETED_PHASE3_RUN_ID"
~~~

The source path must be the exact source DB that produced the selected Phase 2 feature run. A fingerprint mismatch blocks the build. Do not point output at Source, Sidecar, Feature Store, or the Phase 3 database.

## 13. Current limitations and release gates

- CI uses synthetic databases; there has been no production Feature Store build, full-market pair count, or live API activation.
- The current Phase 2 / Source / Sidecar coverage issue remains a separate blocker. Phase 4 cannot manufacture missing history.
- The candidate safety gate can skip very high-prevalence companies as candidate seeds; inspect those metadata counts before treating a graph as comprehensive.
- The random-overlap baseline is a transparent approximation, not a formal null model or independent ground-truth validation.
- Co-presence in disclosed lists is not proof of undisclosed holdings, a sale, a trade, social ties, or coordination.
- No merge, production rollout, database rebuild, source mutation, Sidecar refresh, or Pages deployment is part of this phase.
