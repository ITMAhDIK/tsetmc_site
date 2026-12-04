# Investor Network — Phase 5 Statistical Validation and False-Positive Controls

**Status:** Implemented as deterministic synthetic validation and a read-only manual-review queue. Real-data validation is a separate CI benchmark; no ground-truth labels or calibrated probabilities are claimed.

## Goals

Phase 5 validates Phase 4's `co_investment_overlap` graph without changing its score formula, candidate rules, data ownership, or the pre-existing event-affinity graph.

It has three distinct evidence tracks:

1. **Known-truth synthetic experiments:** planted co-investment pairs and explicitly negative random-control investors permit empirical precision, recall, false-positive rate (FPR), and false-discovery rate (FDR) to be calculated for that synthetic population.
2. **Negative-control perturbations:** independent investor timeline shifts, generic-name identities, market-price/share-scale perturbations, corporate-action exclusions, and incomplete observations test whether the graph reacts to irrelevant or adverse changes as expected.
3. **Manual real-edge review:** a deterministic, score-stratified sample is exported from a completed Phase 4 graph, including the underlying evidence ledger. Human labels remain blank until reviewed.

These tracks must not be conflated. Synthetic FPR is not a forecast of real-market FPR. The 147-workbook affinity test collection has no independently validated pair labels; its output is a real-data stress/benchmark report, not ground truth for Phase 4.

## Synthetic design

Run 20 deterministic repetitions by default. Each repetition contains 24 canonical investors: six predeclared positive pairs, each sharing two distinct economic companies on four exact observation dates, and twelve negative-control investors. Each negative control samples three companies from a shared 20-company pool and independently samples observation dates for each company. This deliberately permits accidental common-company and common-date overlaps, so the negative set is not trivially disjoint. Labels are generated before graph construction and never inferred from the graph.

Reported metrics include TP, FP, FN, TN, precision, recall, FPR, FDR, and candidate-edge count. A ranking hit fraction is retained as a descriptive ranking diagnostic; it is not a calibrated ranking probability.

The temporal negative control independently shifts each investor's complete observation timeline. It preserves within-investor temporal spacing and company membership but disrupts same-calendar-date overlap. Its edge count and error metrics are reported per repetition. It is a permutation diagnostic, not a formal p-value or exchangeability proof.

## Perturbation controls

- **Common names:** name-only / unsupported identity namespaces must be rejected and cannot add nodes or edges.
- **Frequent companies:** Phase 4 rarity weighting and high-prevalence candidate-seed guard remain active; Phase 5 preserves the relevant engine metrics.
- **Price and capital scale:** changing extra price/value fields or multiplying shares does not alter a co-presence edge. Price/value is not an input to Phase 4's co-holding score.
- **Corporate actions:** an action guard may remove supporting observations; it must never create new edges.
- **Equivalent share lines:** Phase 4's manually verified, effective-dated family registry collapses aliases to one economic-company witness. Phase 5 does not auto-create family approvals.
- **Incomplete data:** 15% deterministic row removal reports retained-edge fraction. This is a sensitivity test, not a missing-at-random assumption. Non-observation remains unknown, never a sale.

## Manual review queue

Create a review queue from a completed graph:

```powershell
python -m investor_relationship_service.phase5_validation --graph-db "D:\PATH\TO\investor_co_investment.sqlite" --review-output "output\phase5_manual_review.json" --review-limit 120 --seed 20261203
```

Sampling is deterministic and stratified across score bands (0–39, 40–59, 60–79, 80–100), then filled from the highest-score remainder if a stratum is empty. The output includes source evidence and empty reviewer fields. It is a review queue, not a statistically weighted probability sample. Review labels should describe evidence quality (e.g. supported / ambiguous / unsupported / insufficient disclosure), not friendship or coordination. Record the reviewer, date, rationale, and any source-row checks outside the graph projection.

## Run synthetic tests

```powershell
python -m investor_relationship_service.phase5_validation --synthetic --seed 20261203 --repetitions 20 --output output\phase5_synthetic_validation.json
python -m pytest -q tests/investor_relationship_service/test_phase5_validation.py
```

## Real 147-workbook dataset benchmark

The repository `ITMAhDIK/tsetmc-affinity-test-data` contains the 147 instrument-history workbooks and its independent `affinity-audit` / `affinity-analyze` tooling. Its own GitHub Actions workflow runs the workbook audit, unit tests, and real-data network analysis; the latest successful run used dataset commit `d6ea5a653bdb33725631d3c1e3aa4f3810ec8667` (workflow run 32). This dataset benchmark is kept in its own repository workflow rather than repeating a second full workbook scan in the main monolithic application test job.

Observed baseline from the successful 2026-12-03 dataset workflow:

- 148 Excel files total, including the classification workbook; 147 instrument-history workbooks.
- 293,533 `holdings_history` rows in the dataset audit; 223,688 observed and 69,845 explicitly not-disclosed rows.
- 153,674 eligible positive-share `share_id` observations and 578 distinct composite identities in the verified-ID network input.
- Zero verified-share-ID candidate pairs at 0, 1, 3, or 5-day windows in that event-affinity analysis.
- 729 exact-legal-name candidate pairs; 14 strong screening candidates, 20 review candidates, and 695 weak/dependent candidates.

This is a valuable negative finding: the test collection currently does not produce verified-ID cross-instrument affinity edges under its own tested semantics. It must not be "fixed" by promoting `ondate_share_id` or names to verified IDs. The 729 name candidates are review leads only. The benchmark exercises the existing event/co-movement affinity research pipeline. It is **not** silently reinterpreted as Phase 4 co-investment labels: its identity, temporal-window, and evidence semantics differ. It provides a real-data stress baseline and helps identify data-quality / high-prevalence / family-name hazards. Phase 4's true real-data quality still requires a Phase 2 Feature Store build plus human review of Phase 4 edges.

## Acceptance interpretation

- Synthetic planted-pair recall and negative-control FPR/FDR are measured and regression-tested. The acceptance envelope is mean recall = 1.0, mean precision >= 0.55, mean FPR <= 0.02, and mean FDR <= 0.50 over the fixed eight-repetition regression test; the CI report runs 20 repetitions.
- Temporal permutation reports the degree to which edges survive destroyed date alignment; unexpected survival must be investigated.
- Price/share-scale and common-name invariance are hard assertions.
- Corporate-action perturbation may lower recall but must not add edges.
- Missingness edge retention is reported, not required to be 100%.
- Ranking quality is currently a diagnostic hit fraction; later labeled review data can support precision@k, recall@k, average precision, and inter-reviewer agreement.
- No p-values, calibrated edge probabilities, causal claims, or social-relationship claims are emitted.

No production DB is mutated. Manual review reads the graph SQLite database with `mode=ro` and `PRAGMA query_only=ON`. No source/Sidecar/Feature Store/Phase 3 DB is written. Phase 5 does not activate or deploy the graph.


## Implementation hardening — 2026-12-04

The review sampler now enforces the requested sample limit exactly, including limits smaller than the number of score bands. It samples in deterministic rounds across non-empty score strata and redistributes unused capacity from sparse bands. This prevents a small requested sample from silently selecting more rows internally and then truncating to the first band(s).

Phase 4 identity evidence counts are based on the recorded provenance status, not a numeric confidence threshold. Confidence remains a separate score input. When equivalent share-line observations collapse into one economic-company witness, the witness-level identity status follows the weakest confidence observation (with inferred status winning a confidence tie); the per-instrument evidence ledger still retains every original line status. Regression tests cover mixed verified/inferred family lines and bounded multi-stratum review samples.
