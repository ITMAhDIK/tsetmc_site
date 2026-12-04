# Phase 2 — Effective-Dated Constituents and Corporate Events

**Branch:** `own_index`  
**Status:** Implemented for the tested SQLite contract; CI passes (57 tests). Production data acceptance remains deferred.

**Latest CI:** [run 47423795632](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47423795632) — 5 Phase 0 + 19 Phase 1 + 20 end-to-end integration + 13 Phase 2 tests passed.  
**Scope:** Sector indices only. This phase is independent of Investor Network.

## Data model

### `sector_index_constituents`

This is the canonical effective-dated membership table. The previous Phase 1 group-only table is migrated to `sector_index_constituents_legacy` and copied forward; the old records are labelled `phase1_legacy`, not represented as independently verified historical facts.

| Field | Purpose |
|---|---|
| `index_id` | Stable group membership namespace, e.g. `sector:10` |
| `ins_code` | Instrument identifier |
| `group_code` | TSETMC group code |
| `valid_from`, `valid_to` | Inclusive membership validity interval |
| `initial_weight` | Weight at admission / initial rebalance when known |
| `adjustment_factor` | Positive cumulative adjustment metadata |
| `eligible`, `exclusion_reason` | Explicit eligibility and exclusion state |
| `source_reference` | Provenance reference |

Membership intervals are scoped to an index namespace and instrument. Overlapping intervals for the same pair are rejected. Closing membership writes an effective end date; older intervals are not overwritten by current group snapshots. `add_membership()` and `close_membership()` also append membership lifecycle events. `transfer_membership()` atomically closes the old group interval on the day before the transfer, opens the new group interval on the effective date, and records the group-change event in both group namespaces.

\n\n### Group-qualified index storage\n\nIndex series are persisted with canonical keys `sector:{group_code}:{series_code}` rather than a group-agnostic series code. This prevents one group's `sector_cap_price` from overwriting another group's series. Existing Phase 1 keys are migrated transactionally, including their stored points. Loading by a short series code is allowed only when it resolves to one group; multi-group callers must pass the group or canonical key.\n\n### `sector_index_constituent_weights`

Stores each calculated constituent weight by index series, instrument, date and weight type. Weights must be in [0, 1], sum to 1 within tolerance, and exactly match the active membership set. The calculation engine now includes applied weights, closing weights, and the active constituent set in each index point; `record_series_weights()` persists closing snapshots under `sector:{group_code}:{series_code}`, including entrants on their admission date. Closing weights are the reported daily constituent weights; applied weights are retained separately for audit.

### `sector_index_events`

Append-only event log with `event_id`, `index_id`, `ins_code`, `event_type`, `effective_date`, `adjustment_factor`, `source_reference` and JSON metadata.

Supported event types:
- Membership: `membership_added`, `membership_removed`, `group_changed`.
- Capital and price events: `capital_increase`, `stock_split`, `bonus_issue`, `rights_issue`, `share_count_change`, `price_adjustment`.
- Distribution: `cash_dividend`.
- Trading status: `suspension`, `resumption`.
- Weights: `weight_rebalance`.

Cash-dividend events must be assigned to an index ID containing `total_return`. They are loaded into the Phase 1 corporate-action engine; price-return series do not apply cash distributions. Capital/share adjustment factors are passed to the existing action engine. Suspension intervals mark affected observations stale; the current engine rejects stale observations rather than silently treating them as normal trading.

## Phase 0/1 integration

The SQLite adapter prefers `sector_index_constituents` when it contains historical records for the requested group/window. It selects instruments from those effective-dated intervals rather than from today's `cSecVal` snapshot. If the history table contains records but none for the requested group/window, it fails closed instead of falling back to current classification. If the table has no records yet, Phase 1's explicit current-snapshot fallback remains available and is labelled in `membership_basis`.

The Phase 2 event adapter validates the event-table contract and ISO effective dates before loading events. It reads events scoped to `sector:{group_code}%`, maps supported corporate events into Phase 1 action objects, and applies suspension/resumption status to observations. Unverified corporate actions remain rejected by the Phase 1 engine. Separate dividend sources are reconciled by instrument and effective date: matching rows are deduplicated, while corporate-action dividend rows absent from a partial separate source are retained.

## Tests and acceptance boundary

The Phase 0/1/2 integration workflow now tests the complete audit → SQLite adapter → four-series engine → index and weight persistence path. `run_loaded_calculation()` persists all four series and all daily weight snapshots in one explicit SQLite transaction; a forced weight-write failure is tested in autocommit mode and rolls back every index and weight write.

Phase 2 tests cover:
- Membership as-of queries, index isolation, interval overlap rejection and interval closure.
- Per-date weight validation, sum-to-one and active-member matching.
- Daily calculated weight persistence for all four series.
- Event provenance, capital-increase factors and dividend isolation to total-return series.
- Suspension state until resumption.
- Legacy Phase 1 membership migration and compatibility.
- Historical membership overriding current group classification, with no silent current-snapshot fallback when history exists.

A passing CI run proves the synthetic SQLite contract and controlled scenarios only. It does not certify the live Tloomberg database, source provenance, full historical group-change coverage, or the real-world completeness of capital/dividend events.

## Remaining work / limitations

1. Existing Phase 1 rows are migrated as `phase1_legacy`; they are not backfilled with true historical dates unless a reliable source provides them.
2. Current group snapshots remain a fallback only when no Phase 2 history has been recorded for any group. That fallback is explicitly labelled and is not acceptable as historical production truth.
3. Corporate-action and suspension events require a source reference. Share-changing events additionally require verified metadata, old/new share counts, and an adjustment factor equal to new_shares / old_shares; cash dividends require a verified positive cash_per_share and a total-return index ID. This code does not independently retrieve or verify Codal announcements.
4. The Phase 1 divisor methodology for IPOs, complete basket turnover, rights issues and complex capital actions still requires separate methodology approval and tests. Phase 2 records the event and factor but does not claim that every corporate-action valuation rule is solved.
5. Suspension handling is fail-closed. A configurable stale-price carry-forward / removal policy remains open.
6. The tested orchestration entry point is `run_loaded_calculation()`. The production scheduler must call this entry point (or the equivalent atomic bundle path) rather than independently saving series and weights.
7. No final full-dataset or live-database validation was run, per the project sequencing decision.

**Do not mark Phase 2 production-accepted until the real historical membership and corporate-event sources are reconciled and independently audited.**
