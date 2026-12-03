# Investor Network — Phase 3 Capital Classification

**Status:** Implemented on fix/backend-stabilization; synthetic tests only; no production activation.  
**Model:** observed_equity_value_tier version 1.0.0.

## 1. Purpose

Phase 3 adds an independent, versioned three-tier investor classification:

1. Tier 1 — Large (بزرگ)
2. Tier 2 — Medium (متوسط)
3. Tier 3 — Small (کوچک)

The first model ranks the scale of disclosed ordinary-equity positions. It does not claim to know the investor's original purchase cost, total wealth, cash invested, realized profit, or beneficial ownership outside disclosed positions.

This is a deterministic relative classifier, not a trained or statistically validated prediction model.

## 2. Instrument scope

Only instruments satisfying all of the following equity_universe fields are included:

- market is TSE, IFB, or IFB_BASE;
- kind is ordinary_equity;
- decision is eligible.

Options, futures, investment funds, debt securities, commodity instruments, subscription rights and unclassified instruments are excluded.

The source equity_universe is opened read-only. The classifier checks that the source file fingerprint matches the fingerprint recorded by the selected Phase 2 feature run. A mismatch blocks the run rather than combining unrelated source and feature snapshots.

## 3. Value measure and window

For each investor and observed date, the classifier sums only positive, valid same-date position_observations.market_value values belonging to eligible ordinary-equity instruments.

The daily value may be partial. Its coverage is:

priced eligible positions / all eligible positions observed for that investor-date

Default configuration:

- rolling observation window: 90 calendar days, inclusive of the as-of date;
- minimum valid investor-date observations: 3;
- minimum priced-position coverage per date: 50%;
- minimum qualified cross-sectional population: 3 investors.

An investor's reference value is the median of valid investor-date values in the window. No dates are forward-filled, interpolated, or invented. The thresholds and configuration are stored with every run.

The measure is an observed mark-to-market proxy, not the amount of money used to buy shares. Exact purchase cost and cash flow are not inferred.

## 4. Relative tiers and ties

The classifier calculates linearly interpolated 33rd and 67th percentile reference-value thresholds for the qualified population.

Tier assignment uses a tie-aware midrank percentile so investors with equal reference values remain in the same tier:

- bottom third: Tier 3 — Small;
- middle third: Tier 2 — Medium;
- top third: Tier 1 — Large.

If the cross-sectional thresholds collapse to the same value, the classifier returns unknown with reason cross_sectional_thresholds_not_separable; it does not fabricate distinctions among tied investors.

## 5. Unknown states

An investor receives unknown rather than a tier when:

- fewer than three valid observed dates meet the coverage rule;
- the qualified population is below the configured minimum;
- all eligible positions on observed dates lack valid same-date prices;
- cross-sectional thresholds cannot distinguish the population.

The per-investor-date inputs and exclusion reasons are retained in capital_classification_inputs.

## 6. Persistence and data ownership

The classifier reads the Phase 2 Feature Store and source equity_universe in SQLite read-only mode. It writes only to a separate classification database.

Tables:

- capital_model_registry: immutable model definition and hash;
- classification_runs: feature run, source fingerprint, window, thresholds, configuration, metrics and status;
- capital_classification_inputs: per-investor/date values, price coverage and inclusion/exclusion reasons;
- investor_capital_tiers: final tier, reference value, percentile rank, coverage and unknown reason.

Runs are append-only. A new model version is required for a changed formula or semantic definition. Later classifiers can use other features without overwriting this model's output.

## 7. Execution

From the repository root in PowerShell:

~~~powershell
python -m py_compile investor_capital_classifier/classifier.py tests/investor_capital_classifier/test_classifier.py
python -m pytest -q tests/investor_capital_classifier
python -m investor_capital_classifier.classifier --features "D:\PATH\TO\investor_features.sqlite" --source "D:\PATH\TO\tsetmc_holdings.sqlite" --output "D:\PATH\TO\investor_capital_classification.sqlite" --window-days 90 --min-valid-snapshots 3 --min-value-coverage 0.5 --min-population 3 --code-version "phase3-1.0.0"
~~~

The source path must be the exact source database that produced the selected feature run. A fingerprint mismatch is a hard stop. Do not point output at either input database.

## 8. Explicit non-goals

Phase 3 does not change Investor Relationship affinity scoring, infer social ties, infer trades, assign purchase-cost tiers, expose a public API, modify source/Sidecar/Feature Store data, merge branches, deploy, or activate production services.

The market database and Phase 2 Feature Store must first pass their own production data preflight before this classifier can produce production classifications.
