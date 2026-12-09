# Sector Indices Project — Authoritative Goal

> **Mandatory instruction for every future phase:** Before planning, coding, reviewing, or testing any phase of this project, read this file from the `own_index` branch in full. Treat it as the authoritative project charter. Do not rely on older phase plans, unrelated project phases, or the Investor Network work. If a proposed change conflicts with this file, stop and resolve the conflict before implementation.

## 1. Project objective

Build this entire project on the Git branch `own_index` of `ITMAhDIK/tsetmc_site`.

For every exchange industry/sector group, provide independent indices that represent the performance of that group (for example automobiles, basic metals, banks, and investment companies). The goal is not merely to invent another generic sector index: Tehran Stock Exchange already publishes industry and sub-industry indices. Tloomberg should build transparent, reliable, analytically richer sector indices and comparisons alongside the existing market indices.

This project is independent of Investor Network / investor relationship features. Do not mix their phases, modules, requirements, data contracts, or tests into this project.

## 2. Two complementary weighting methods

Each sector must have at least two complementary index families:

1. **Sector capitalization-weighted index:** larger companies have greater influence, based on their eligible market capitalization.
2. **Sector equal-weighted index:** companies have equal weights at scheduled rebalancing, so the index reflects the typical constituent rather than being dominated by the largest companies.

For constituent \(i\) and date \(t\):

- \(P_{i,t}\): appropriately adjusted share price.
- \(Q_{i,t}\): shares outstanding at the relevant date.
- \(M_{i,t}=P_{i,t}Q_{i,t}\): market capitalization (subject to the chosen price/return convention and corporate-action treatment).

A basic capitalization-weighted index can be represented as:

\[
I_t = \frac{\sum_{i=1}^{N} P_{i,t}Q_{i,t}}{D_t}
\]

where divisor \(D_t\) maintains index continuity and is adjusted for non-market events such as capital changes and constituent additions/removals.

The constituent weight is:

\[
w_{i,t}=\frac{M_{i,t}}{\sum_j M_{j,t}}
\]

and the approximate daily index return is:

\[
R_t=\sum_i w_{i,t-1}r_{i,t}
\]

For an equal-weighted index, weights are equal at the scheduled rebalance:

\[
w_i=\frac{1}{N}
\]

The daily return between rebalances is:

\[
R_t=\sum_i w_{i,t-1}r_{i,t}
\]

and the chained index level is:

\[
I_t=I_{t-1}(1+R_t)
\]

Do not silently assume daily equal-weight rebalancing. The preferred initial design is monthly rebalancing; quarterly rebalancing may be implemented as an alternative for international comparability. Constituents' weights drift with relative performance between rebalance dates.

## 3. Price return versus total return

A critical distinction must be maintained:

- **Price return** indices reflect price movements only.
- **Total return** indices also account for cash distributions/dividends according to a documented reinvestment convention.

The Tehran market's headline overall index is a price-and-cash-return index. Therefore, a sector price index must not be presented as directly equivalent to it. Build both price-return and total-return versions for both weighting methods, subject to Phase 0 confirming that the required historical inputs exist and can be sourced reliably.

The four target series per sector are:

| Series key | Meaning |
|---|---|
| `sector_cap_price` | Capitalization-weighted price index |
| `sector_equal_price` | Equal-weighted price index |
| `sector_cap_total_return` | Capitalization-weighted total-return index |
| `sector_equal_total_return` | Equal-weighted total-return index |

Use a common base level of 1000 and a common start date for all four series where data coverage permits. Record exceptions and differing start dates explicitly; never fabricate history to force alignment.

## 4. Methodology decisions that must be explicit

The implementation must document and test:

1. Whether capitalization weighting uses total shares outstanding or free-float-adjusted shares. Total market capitalization is a valid baseline; a free-float-adjusted variant is valuable and should be considered if reliable float history exists. Do not mix these conventions without distinct series and names.
2. Corporate actions: capital increases, stock splits, cash dividends, IPOs, delistings, constituent additions/removals, and other non-price events.
3. Suspended symbols: define how the last valid price is carried, how long suspensions are treated, and how stale prices are flagged. A stale price must not be mistaken for normal market performance.
4. Historical group membership: retain effective dates for group changes and constituent changes. Avoid survivorship bias by using the constituents that actually belonged to the group on each historical date.
5. Equal-weight rebalancing: monthly is the preferred initial cadence; quarterly can be an explicitly separate methodology variant.
6. Missing and invalid data: define eligibility, exclusions, stale-data limits, and audit trails. Never silently drop a constituent.

Any methodology choice not conclusively determined by available data must be marked as an open decision and justified before implementation.

## 5. Group classification and universe

Use TSETMC group fields:

- `cSecVal`: group code.
- `lSecVal`: group name.

A current project reference file is reported to contain 724 instruments and 47 group codes. These are starting reference figures only, not proof of complete market coverage. Compare the reference file against the actual instrument universe and all supported market segments. Do not treat the 724 instruments or 47 groups as a complete universe without evidence.

The intended coverage audit includes:
- Tehran Stock Exchange.
- Iran Fara Bourse.
- ETFs.
- Commodity market.
- Energy market.

Not every instrument in every market is necessarily eligible for an equity sector index. Define eligibility by instrument type and available data, and record excluded instruments with explicit reasons rather than silently omitting them.

## 6. Tloomberg sector page and analytics

Each sector page is intended to include:

- A chart comparing capitalization-weighted and equal-weighted indices on a percentage-return basis.
- Relative-strength comparison against the overall market index, using compatible return conventions.
- A heatmap of the sector's constituents.
- Sector rankings by 5-, 20-, and 60-trading-day returns.
- Counts of advancing and declining constituents.
- A measure of how concentrated sector performance is among the largest contributors.
- Sector rankings by momentum and risk, with definitions documented.

The two primary dashboard series should be the capitalization-weighted and equal-weighted indices. Price-return and total-return variants should remain available and clearly labelled.

## 7. Phase 0 — Data and infrastructure audit

**Priority: highest for production data integration. The live-database audit remains the acceptance gate for production use; it does not prevent isolated engine development and controlled validation on the user-designated workbook subset.**

Audit the existing Tloomberg data and infrastructure:

1. Complete instrument universe and exchange/market coverage.
2. `cSecVal` and `lSecVal` availability, validity, and consistency per instrument and over time where possible.
3. Daily historical prices for every relevant instrument, including adjustment conventions and date coverage.
4. Historical shares outstanding (`Q_{i,t}`) and the source and reliability of each observation.
5. Capital-increase history and changes in shares outstanding.
6. Cash dividends and all required inputs/conventions for total-return calculations.
7. Suspended, delisted, newly listed, and group-changed instruments, including historical effective dates.
8. Coverage across TSE, Fara Bourse, ETFs, commodity, and energy markets, with instrument eligibility distinguished from mere universe presence.
9. Existing database tables, ingestion jobs, sidecars, APIs, and frontend data contracts that may be reused safely.
10. Data quality: duplicate records, gaps, impossible values, stale observations, inconsistent identifiers, and date alignment.

The 724-instrument / 47-group reference must be reconciled against the real project universe. Produce explicit counts and lists for matched, missing, extra, invalid, and unclassified instruments. Every unmatched or excluded instrument must have a recorded reason and source evidence.

### Phase 0 deliverables

- A data coverage and quality report.
- A complete audited list of groups and their constituents.
- A reconciliation report for the 724-instrument / 47-group reference versus the actual universe.
- A missing-data and exception register.
- A field-level source-of-truth matrix, including provenance and historical coverage.
- An infrastructure/data-contract map identifying reusable existing components.
- A list of unresolved methodology decisions and whether the available data can support each target series.
- A Phase 0 acceptance report with reproducible commands and test evidence.

### Phase 0 acceptance criteria

- No instrument is omitted solely because it is absent from the reference file without a recorded, evidence-based reason.
- Every in-scope instrument is classified as included, excluded with reason, or unresolved.
- Group codes and names are validated; unknown or conflicting classifications are surfaced.
- Historical coverage is quantified per required field and market segment.
- Data sources and adjustment conventions are documented for every field used in index calculations.
- The feasibility of all four target series is assessed separately.
- No index calculation is declared production-ready based only on the current reference file.

## 8. Required workflow for all future phases

For every phase:

1. Read this entire `PROJECT_GOAL.md` from branch `own_index` before doing any work.
2. Inspect the current `own_index` codebase and actual data structures. Do not assume that old summaries describe the current repository.
3. Keep all project changes on `own_index`; do not commit project work to `main` or unrelated branches.
4. Define phase scope, dependencies, deliverables, and measurable acceptance criteria before implementation.
5. Write tests before or alongside implementation. Include unit, integration, regression, data-quality, and performance tests where relevant.
6. Run tests against representative test data and, when feasible, realistic project data. Report exact commands and results.
7. Never claim a phase is complete while required tests are failing, skipped without justification, or not run.
8. Do not silently weaken tests, acceptance criteria, data validation, or error handling to obtain a green result.
9. Preserve backward compatibility and existing data unless a documented migration explicitly requires a change.
10. Update this file only through a deliberate, documented project decision. This file is the durable source of truth for subsequent work.

## 9. Project boundaries

This repository and branch are being used here for the sector-index project. Investor Network, investor affinity, investor relationship graphs, and their phases are separate work and must not be introduced as dependencies or conflated with sector-index phases.

**Current sequencing decision (2026-12-09):** The authorized workbook-validation scope on `own_index` is exactly the 47 files pinned in `tests/fixtures/sector_index_phase123_47_manifest.json` and `tests/fixtures/sector_index_phase0_workbooks.tsv`, sourced from dataset commit `679ecac29ecf182da00c64c2400ef84664947ab2`. The previously appended 48th workbook is outside the current scope and must not be included. Do not run the 249-workbook/full-dataset validation unless the owner explicitly authorizes it. Phase 0's production-database acceptance remains required before production integration/publication, but does not block isolated engine development and tests on the exact 47 selected files and synthetic fixtures.
