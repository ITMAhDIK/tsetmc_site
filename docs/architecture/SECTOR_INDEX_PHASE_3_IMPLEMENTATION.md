# Sector Index Phase 3 — Resumable Backfill & Incremental Publication

## Scope

Phase 3 adds bounded group-level workers, one serialized SQLite writer, durable date checkpoints, staged output generations, crash-safe promotion, and a correctness-first daily refresh entry point. All writes are directed to the Sector Index service-owned database. Market Data, holdings source DB and Sidecar remain read-only and outside this service's write boundary.

## Execution contract

- run_backfill_groups(repository, jobs, ...) accepts one immutable input snapshot per sector group.
- At most max_workers group calculations execute concurrently. New tasks are submitted only as earlier tasks complete.
- Every persistence operation is sent through SQLiteWriter, whose bounded queue has one owning thread.
- Calculation rows are staged by run ID. A date checkpoint and its staged rows are committed in the same SQLite transaction.
- The run fingerprint is the Phase 1 engine SHA-256 fingerprint. A retry resumes only the exact same input generation; changed input creates a new run.
- Promotion replaces the currently published rows for the affected index variants in one transaction. A failure before promotion leaves the previous published generation intact.
- A completed run with the same fingerprint is idempotent and returns already_complete.
- run_incremental_calculation deliberately recalculates the complete supplied source snapshot. The current engine is path-dependent; it must not calculate only the newest dates without restoring prior weights, divisor and rebalance state. This is a safe incremental publication contract, not yet a constant-time continuation algorithm.
- When validated dividend/action coverage is not supplied, only the two price-index variants are generated. Total-return series are never fabricated.

## Storage additions

- index_daily_values_staging: unpublished rows keyed by run, index and date.
- calculation_checkpoints: last committed date, staged row count and rolling SHA-256 checksum.
- calculation_runs: running/failed/success state and immutable input fingerprint.

WAL mode, busy timeout, transactional batches and a single writer thread are used for the service-owned SQLite file. Read-only repositories cannot initialize or write.

## Run locally

    PYTHONPATH=. python -m pytest -q tests/sector_index_service/test_phase3_pipeline.py
    PYTHONPATH=. python -m pytest -q tests/sector_index_service
    ruff check sector_index_service tests/sector_index_service

## Verification boundary

Tests use disposable SQLite databases and synthetic, fully specified observations. They cover all four variants with explicit synthetic dividend coverage, price-only behavior when coverage is absent, multi-group concurrency, bounded writer queue, same-input idempotency, crash-before-promotion recovery, checkpoint resume, and preservation of the previously published generation.

### Selected real-workbook integration test

The pinned fixture `ITMAhDIK/tsetmc-affinity-test-data@d6ea5a653bdb33725631d3c1e3aa4f3810ec8667` is also exercised by `tests/sector_index_service/test_real_testdata.py`:

- Phase 0 audits all 147 instrument workbooks and the classification workbook.
- The end-to-end Phase 1–3 test loads every eligible workbook matched to the selected current classification (114 instruments in this pinned snapshot), checks same-day price/share conflicts, and uses every aligned date available for each instrument.
- Each instrument is isolated into its own test group because the workbooks have non-identical observation calendars. This tests real observation ingestion, index calculation, SQLite writer/backfill, publication, and idempotent rerun without inventing synchronized market sessions or forward-filling missing observations.
- Phase 2 stores the current classification as `INFERRED` historical membership and verifies that the management layer does not promote it into calculation-eligible membership. It is not treated as verified historical sector membership.
- The real sample produces only cap-weighted and equal-weighted **price** series. Total-return series remain unsupported because the selected files do not establish complete verified dividend coverage.
- All persistence tests use a disposable temporary SQLite database; the source workbooks are opened read-only.

This is a real-data pipeline integration test, not an official-close or exchange-wide benchmark certification. It does not test a multi-constituent historical sector basket from these workbooks because the fixture does not establish historical group membership and complete synchronized sessions. Multi-constituent weighting, membership changes, and corporate-action mechanics remain covered by controlled synthetic integration fixtures.

This does not certify exchange-wide historical prices, complete issued-share observations, official close equivalence, historical sector membership, suspension history, or a real cash-dividend ledger. Those source limitations remain explicit Phase 0/2 data gates and must not be hidden by synthetic tests.

No production database write, schedule activation, frontend exposure, merge, or deployment is performed by Phase 3.
